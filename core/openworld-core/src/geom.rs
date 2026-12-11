// SPDX-License-Identifier: Apache-2.0

use image::{Rgb, RgbImage};
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Rect {
    pub x: u32,
    pub y: u32,
    pub w: u32,
    pub h: u32,
}

impl Rect {
    pub fn short(self) -> u32 {
        self.w.min(self.h)
    }

    pub fn area(self) -> u64 {
        self.w as u64 * self.h as u64
    }

    pub fn intersection(self, other: Rect) -> Option<Rect> {
        let x0 = self.x.max(other.x);
        let y0 = self.y.max(other.y);
        let x1 = self.x.saturating_add(self.w).min(other.x.saturating_add(other.w));
        let y1 = self.y.saturating_add(self.h).min(other.y.saturating_add(other.h));
        if x1 <= x0 || y1 <= y0 {
            None
        } else {
            Some(Rect { x: x0, y: y0, w: x1 - x0, h: y1 - y0 })
        }
    }

    pub fn iou(self, other: Rect) -> f32 {
        let Some(inter) = self.intersection(other) else {
            return 0.0;
        };
        let union = self.area() + other.area() - inter.area();
        if union == 0 {
            0.0
        } else {
            inter.area() as f32 / union as f32
        }
    }

    /// The part of this box inside a `width` by `height` picture. A box wholly outside is `None`.
    pub fn clamp(self, width: u32, height: u32) -> Option<Rect> {
        if self.w == 0 || self.h == 0 || width == 0 || height == 0 || self.x >= width || self.y >= height {
            return None;
        }
        let x = self.x.min(width.saturating_sub(1));
        let y = self.y.min(height.saturating_sub(1));
        let w = self.w.min(width - x);
        let h = self.h.min(height - y);
        if w == 0 || h == 0 {
            None
        } else {
            Some(Rect { x, y, w, h })
        }
    }
}

/// How the detection image was produced from the original frame.
#[derive(Clone, Copy, Debug)]
pub struct FrameMap {
    /// Multiply a detection-image x length by this to get original pixels.
    pub det_to_orig_x: f32,
    /// Multiply a detection-image y length by this to get original pixels.
    pub det_to_orig_y: f32,
}

impl FrameMap {
    pub fn identity() -> Self {
        Self { det_to_orig_x: 1.0, det_to_orig_y: 1.0 }
    }

    pub fn uniform(scale: f32) -> Self {
        Self { det_to_orig_x: scale, det_to_orig_y: scale }
    }

    pub fn to_original(self, det: Rect) -> Rect {
        Rect {
            x: (det.x as f32 * self.det_to_orig_x).round() as u32,
            y: (det.y as f32 * self.det_to_orig_y).round() as u32,
            w: (det.w as f32 * self.det_to_orig_x).round().max(1.0) as u32,
            h: (det.h as f32 * self.det_to_orig_y).round().max(1.0) as u32,
        }
    }
}

/// Resize so the long side is `long_side`, with an area filter. Never enlarges.
/// A detector reads camera pixels, and a point sample of a large frame aliases
/// the faces it looks for.
pub fn resize_long_side_smooth(src: &RgbImage, long_side: u32) -> (RgbImage, FrameMap) {
    let (w, h) = src.dimensions();
    let long = w.max(h);
    if long_side == 0 || long <= long_side {
        return (src.clone(), FrameMap::identity());
    }
    let scale = long_side as f32 / long as f32;
    let nw = ((w as f32 * scale).round() as u32).max(1);
    let nh = ((h as f32 * scale).round() as u32).max(1);
    let dst = shrink_area(src, nw, nh);
    (dst, FrameMap { det_to_orig_x: w as f32 / nw as f32, det_to_orig_y: h as f32 / nh as f32 })
}

/// Fixed-point one: a pixel's weights add up to exactly this.
const AREA_ONE: u32 = 1 << 12;

/// The largest shrink the area average takes. A scan stays under 40.
const MAX_AREA_RATIO: u32 = 64;

/// Which source pixels one output pixel covers along one axis, and how much of each.
struct Spans {
    first: Vec<u32>,
    /// `weights[offset[i]..offset[i + 1]]` belong to output pixel `i`.
    offset: Vec<u32>,
    weights: Vec<u16>,
}

fn spans(src: u32, dst: u32) -> Spans {
    let step = f64::from(src) / f64::from(dst);
    let mut out = Spans { first: Vec::with_capacity(dst as usize), offset: vec![0], weights: Vec::new() };
    for i in 0..dst {
        let (a, b) = (f64::from(i) * step, f64::from(i + 1) * step);
        let first = a.floor() as u32;
        let last = ((b.ceil() as u32).max(first + 1) - 1).min(src - 1);
        let start = out.weights.len();
        let mut sum = 0u32;
        for p in first..=last {
            let cover = (b.min(f64::from(p + 1)) - a.max(f64::from(p))).max(0.0) / step;
            let weight = (cover * f64::from(AREA_ONE)).round() as u32;
            sum += weight;
            out.weights.push(weight as u16);
        }
        // Rounding must not brighten or darken: the largest weight takes the remainder.
        if let Some(largest) = out.weights[start..].iter_mut().max_by_key(|w| **w) {
            *largest = (u32::from(*largest) + AREA_ONE).saturating_sub(sum) as u16;
        }
        out.first.push(first);
        out.offset.push(out.weights.len() as u32);
    }
    out
}

/// Shrink by averaging the area each output pixel covers. Every source pixel
/// counts, so a small face is not aliased away, and a 4K frame takes a few
/// milliseconds: integers only, and the rows are shared between the cores.
/// Enlarging is not this function's job; that goes through the smooth filter.
pub fn shrink_area(src: &RgbImage, nw: u32, nh: u32) -> RgbImage {
    let (w, h) = src.dimensions();
    let (nw, nh) = (nw.max(1), nh.max(1));
    // Past this ratio the fixed-point weights of one output pixel no longer
    // add up to one. No scan shrinks that far; the smooth filter is exact.
    let far = w / nw > MAX_AREA_RATIO || h / nh > MAX_AREA_RATIO;
    if w == 0 || h == 0 || nw > w || nh > h || far {
        return image::imageops::resize(src, nw, nh, image::imageops::FilterType::Triangle);
    }
    if (nw, nh) == (w, h) {
        return src.clone();
    }
    let row_len = nw as usize * 3;
    let mut dst = vec![0u8; row_len * nh as usize];
    let pixels: &[u8] = src.as_raw();
    // A whole-number ratio is a plain block average: no weights, a few
    // additions a pixel. The detection size is chosen so this is the usual case.
    let k = (w / nw) as usize;
    let whole = k >= 2 && w == nw * k as u32 && h == nh * k as u32;
    let (xs, ys) = if whole { (spans(1, 1), spans(1, 1)) } else { (spans(w, nw), spans(h, nh)) };
    let blocks = |first_row: usize, rows: &mut [u8]| {
        let mut acc = vec![0u32; row_len];
        let (area, stride) = ((k * k) as u32, w as usize * 3);
        for (i, out) in rows.chunks_exact_mut(row_len).enumerate() {
            let top = (first_row + i) * k;
            if k == 2 {
                // Halving is the usual case, and worth its own loop.
                let (upper, lower) = pixels[top * stride..(top + 2) * stride].split_at(stride);
                for ((o, a), b) in out.chunks_exact_mut(3).zip(upper.chunks_exact(6)).zip(lower.chunks_exact(6)) {
                    for c in 0..3 {
                        o[c] = ((u16::from(a[c]) + u16::from(a[c + 3]) + u16::from(b[c]) + u16::from(b[c + 3]) + 2) >> 2) as u8;
                    }
                }
                continue;
            }
            acc.fill(0);
            for line in pixels[top * stride..(top + k) * stride].chunks_exact(stride) {
                for (cell, block) in acc.chunks_exact_mut(3).zip(line.chunks_exact(3 * k)) {
                    for px in block.chunks_exact(3) {
                        cell[0] += u32::from(px[0]);
                        cell[1] += u32::from(px[1]);
                        cell[2] += u32::from(px[2]);
                    }
                }
            }
            for (o, a) in out.iter_mut().zip(&acc) {
                *o = ((a + area / 2) / area) as u8;
            }
        }
    };
    let weighted = |first_row: usize, rows: &mut [u8]| {
        let mut across = vec![0u32; row_len];
        let mut acc = vec![0u32; row_len];
        for (k, out) in rows.chunks_exact_mut(row_len).enumerate() {
            let y = first_row + k;
            acc.fill(0);
            let weights = &ys.weights[ys.offset[y] as usize..ys.offset[y + 1] as usize];
            for (j, wy) in weights.iter().enumerate() {
                let sy = ys.first[y] as usize + j;
                let line = &pixels[sy * w as usize * 3..(sy + 1) * w as usize * 3];
                for (x, cell) in across.chunks_exact_mut(3).enumerate() {
                    let taps = &xs.weights[xs.offset[x] as usize..xs.offset[x + 1] as usize];
                    let from = &line[xs.first[x] as usize * 3..];
                    let (mut r, mut g, mut b) = (0u32, 0u32, 0u32);
                    for (px, wx) in from.chunks_exact(3).zip(taps) {
                        let wx = u32::from(*wx);
                        r += u32::from(px[0]) * wx;
                        g += u32::from(px[1]) * wx;
                        b += u32::from(px[2]) * wx;
                    }
                    cell[0] = r >> 4;
                    cell[1] = g >> 4;
                    cell[2] = b >> 4;
                }
                let wy = u32::from(*wy);
                for (a, v) in acc.iter_mut().zip(&across) {
                    *a += v * wy;
                }
            }
            for (o, a) in out.iter_mut().zip(&acc) {
                *o = ((a + (1 << 19)) >> 20).min(255) as u8;
            }
        }
    };
    let fill = |first_row: usize, rows: &mut [u8]| if whole { blocks(first_row, rows) } else { weighted(first_row, rows) };
    let cores = std::thread::available_parallelism().map_or(1, |n| n.get()).min(4);
    let bands = if u64::from(w) * u64::from(h) < 500_000 { 1 } else { cores.min(nh as usize) };
    if bands <= 1 {
        fill(0, &mut dst);
    } else {
        let rows_each = (nh as usize).div_ceil(bands);
        std::thread::scope(|scope| {
            for (band, rows) in dst.chunks_mut(rows_each * row_len).enumerate() {
                let fill = &fill;
                scope.spawn(move || fill(band * rows_each, rows));
            }
        });
    }
    RgbImage::from_raw(nw, nh, dst).expect("the buffer is nw x nh x 3")
}

pub fn crop(img: &RgbImage, rect: Rect) -> Option<RgbImage> {
    let rect = rect.clamp(img.width(), img.height())?;
    Some(image::imageops::crop_imm(img, rect.x, rect.y, rect.w, rect.h).to_image())
}

pub fn paint(canvas: &mut RgbImage, sprite: &RgbImage, x: u32, y: u32) {
    let (cw, ch) = canvas.dimensions();
    let (sw, sh) = sprite.dimensions();
    for yy in 0..sh {
        for xx in 0..sw {
            let dx = x + xx;
            let dy = y + yy;
            if dx < cw && dy < ch {
                canvas.put_pixel(dx, dy, *sprite.get_pixel(xx, yy));
            }
        }
    }
}

pub fn blank(w: u32, h: u32) -> RgbImage {
    RgbImage::from_pixel(w, h, Rgb([255, 255, 255]))
}

fn measured_step(fps: f64) -> f64 {
    if fps <= 5.0 {
        1.0
    } else {
        fps / 5.0
    }
}

/// Frame indexes the detector will see.
/// `measured` is the frame on screen at each 5 Hz tick. `complete` is every frame.
/// Tick `k` is time `k/5` seconds, so the index is `floor(k * fps / 5)`.
pub fn sample_indices(frame_count: u64, fps: f64, measured: bool) -> Vec<u64> {
    if frame_count == 0 {
        return Vec::new();
    }
    if !measured {
        return (0..frame_count).collect();
    }
    let step = measured_step(fps);
    if !(step > 0.0) || !step.is_finite() {
        return vec![0];
    }
    let mut out = Vec::new();
    let mut tick = 0u64;
    while tick <= frame_count {
        let t = tick as f64 * step;
        if !t.is_finite() || t >= frame_count as f64 {
            break;
        }
        let idx = t.floor() as u64;
        if idx < frame_count && out.last().copied() != Some(idx) {
            out.push(idx);
        }
        tick += 1;
    }
    if out.is_empty() {
        out.push(0);
    }
    out
}

/// Frames on screen at each 5 Hz tick, from each frame's display time.
/// `delays` is seconds. A frame that stays up across a tick is kept once.
/// A constant delay matches `sample_indices` for that rate.
pub fn frames_on_screen(delays: &[f64]) -> Vec<u64> {
    if delays.is_empty() {
        return Vec::new();
    }
    let mut starts = Vec::with_capacity(delays.len());
    let mut end = 0.0;
    for delay in delays {
        if !delay.is_finite() || *delay < 0.0 {
            return vec![0];
        }
        starts.push(end);
        end += delay;
    }
    if !(end > 0.0) || !end.is_finite() {
        return vec![0];
    }
    let mut out = Vec::new();
    let mut tick = 0u64;
    loop {
        let when = tick as f64 / 5.0;
        // A sum of 1/24 can land a hair past the even end and invent a last tick.
        if !when.is_finite() || when + 1e-9 >= end {
            break;
        }
        let idx = match starts.binary_search_by(|start| start.partial_cmp(&when).unwrap_or(std::cmp::Ordering::Less)) {
            Ok(found) => found,
            Err(insert) => insert.saturating_sub(1),
        };
        let idx = idx as u64;
        if out.last().copied() != Some(idx) {
            out.push(idx);
        }
        tick += 1;
        if tick > 1_000_000 {
            break;
        }
    }
    if out.is_empty() {
        out.push(0);
    }
    out
}

/// Whether frame `index` is on screen at the next 5 Hz tick.
/// `next_tick` starts at 0. A skipped index advances the clock, so one missing
/// frame does not stall the rest of the video.
pub fn take_measured_sample(index: u64, next_tick: &mut u64, fps: f64) -> bool {
    let step = measured_step(fps);
    if !(step > 0.0) || !step.is_finite() {
        return false;
    }
    let mut hops = 0u64;
    loop {
        let t = *next_tick as f64 * step;
        if !t.is_finite() {
            return false;
        }
        let want = t.floor() as u64;
        if index < want {
            return false;
        }
        if index == want {
            *next_tick = next_tick.saturating_add(1);
            let mut extra = 0u32;
            while extra < 8 {
                let later = *next_tick as f64 * step;
                if !later.is_finite() || later.floor() as u64 != index {
                    break;
                }
                *next_tick = next_tick.saturating_add(1);
                extra += 1;
            }
            return true;
        }
        *next_tick = next_tick.saturating_add(1);
        hops += 1;
        if hops > index.saturating_add(1) {
            return false;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_wide_face_on_a_tall_frame_keeps_the_short_side() {
        // Height is the long side, so the two axes do not share one scale.
        let (_dst, map) = resize_long_side_smooth(&blank(241, 322), 320);
        let det = Rect { x: 0, y: 0, w: 120, h: 111 };
        let orig = map.to_original(det);
        assert!(orig.short() >= 112, "short side {} from {}x{}", orig.short(), orig.w, orig.h);
    }

    #[test]
    fn a_very_large_shrink_stays_flat() {
        // Past the ratio the integer weights hold, the smooth filter takes over.
        let flat = RgbImage::from_pixel(1300, 200, Rgb([201, 7, 99]));
        let small = shrink_area(&flat, 10, 2);
        assert_eq!(small.dimensions(), (10, 2));
        assert!(small.pixels().all(|p| p.0.iter().zip([201u8, 7, 99]).all(|(a, b)| a.abs_diff(b) <= 1)));
    }

    #[test]
    fn shrinking_averages_every_source_pixel() {
        // A flat picture stays flat at any ratio: the weights of a pixel add up to one.
        let flat = RgbImage::from_pixel(1000, 777, Rgb([201, 7, 99]));
        for (nw, nh) in [(500, 388), (333, 259), (1, 1), (999, 776), (1000, 777)] {
            let small = shrink_area(&flat, nw, nh);
            assert_eq!(small.dimensions(), (nw, nh));
            assert!(small.pixels().all(|p| *p == Rgb([201, 7, 99])), "{nw}x{nh}");
        }
        // One white pixel in a 4x4 black block is one sixteenth of the output pixel,
        // wherever it sits. A filter that samples points would lose it or keep all of it.
        for (x, y) in [(0, 0), (3, 3), (1, 2)] {
            let mut block = RgbImage::new(8, 4);
            block.put_pixel(x, y, Rgb([255, 255, 255]));
            let small = shrink_area(&block, 2, 1);
            assert_eq!(small.get_pixel(0, 0)[0], 16, "{x},{y}");
            assert_eq!(small.get_pixel(1, 0)[0], 0);
        }
        // A whole-number ratio averages whole blocks, and matches the weighted path.
        let odd = RgbImage::from_fn(1280, 720, |x, y| Rgb([(x * 7 % 256) as u8, (y * 13 % 256) as u8, ((x ^ y) % 256) as u8]));
        let halved = shrink_area(&odd, 640, 360);
        let p = |x: u32, y: u32| u32::from(odd.get_pixel(x, y)[0]);
        assert_eq!(u32::from(halved.get_pixel(10, 20)[0]), (p(20, 40) + p(21, 40) + p(20, 41) + p(21, 41) + 2) / 4);
        let third = shrink_area(&odd, 427, 240);
        assert_eq!(third.dimensions(), (427, 240));
        // A picture large enough to be split between cores gives the same pixels as one core's rows.
        let big = RgbImage::from_fn(1600, 900, |x, y| Rgb([(x % 251) as u8, (y % 241) as u8, ((x + y) % 239) as u8]));
        let small = shrink_area(&big, 640, 360);
        let reference = image::imageops::resize(&big, 640, 360, image::imageops::FilterType::Triangle);
        let worst = small.as_raw().iter().zip(reference.as_raw()).map(|(a, b)| a.abs_diff(*b)).max().unwrap();
        assert!(worst <= 40, "{worst}");
        let mean: f64 = small.as_raw().iter().zip(reference.as_raw()).map(|(a, b)| f64::from(a.abs_diff(*b))).sum::<f64>()
            / small.as_raw().len() as f64;
        assert!(mean < 6.0, "{mean}");
        // Enlarging is handed to the smooth filter.
        assert_eq!(shrink_area(&flat, 2000, 1554).dimensions(), (2000, 1554));
    }

    #[test]
    fn a_box_outside_the_picture_is_not_a_box() {
        assert_eq!(Rect { x: 500, y: 0, w: 10, h: 10 }.clamp(100, 100), None);
        assert_eq!(Rect { x: 95, y: 0, w: 10, h: 10 }.clamp(100, 100), Some(Rect { x: 95, y: 0, w: 5, h: 10 }));
    }

    fn kept(fps: f64, frames: u64) -> Vec<u64> {
        let mut tick = 0u64;
        (0..frames).filter(|&index| take_measured_sample(index, &mut tick, fps)).collect()
    }

    #[test]
    fn measured_is_five_frames_a_second() {
        let idx = sample_indices(90, 30.0, true);
        assert_eq!(idx, vec![0, 6, 12, 18, 24, 30, 36, 42, 48, 54, 60, 66, 72, 78, 84]);
        assert_eq!(sample_indices(5, 30.0, false).len(), 5);
    }

    #[test]
    fn film_rate_samples_the_frame_on_screen() {
        // 48 frames at 24 fps is two seconds. The frame on screen at each 5 Hz tick
        // is floor(k * 4.8), not the following frame the scan used to keep.
        let on_screen = vec![0, 4, 9, 14, 19, 24, 28, 33, 38, 43];
        assert_eq!(sample_indices(48, 24.0, true), on_screen);
        assert_eq!(kept(24.0, 48), on_screen);
        assert_ne!(kept(24.0, 48), vec![0, 5, 10, 15, 20, 24, 29, 34, 39, 44]);
        assert_eq!(kept(30.0, 90), sample_indices(90, 30.0, true));
        assert_eq!(kept(29.97, 60), sample_indices(60, 29.97, true));
        assert_eq!(kept(10.0, 20), sample_indices(20, 10.0, true));
        assert_eq!(kept(1.0, 8), sample_indices(8, 1.0, true));
        assert_eq!(kept(0.0, 4), sample_indices(4, 0.0, true));
    }

    #[test]
    fn a_held_frame_is_on_screen_at_the_sample_tick() {
        let mut delays = vec![0.04; 20];
        delays[9] = 2.0;
        let duration: f64 = delays.iter().sum();
        let average = delays.len() as f64 / duration;
        let by_rate = sample_indices(delays.len() as u64, average, true);
        assert!(!by_rate.contains(&9), "{by_rate:?}");
        let on_screen = frames_on_screen(&delays);
        assert!(on_screen.contains(&9), "{on_screen:?}");
        let film: Vec<f64> = (0..48).map(|_| 1.0 / 24.0).collect();
        assert_eq!(frames_on_screen(&film), sample_indices(48, 24.0, true));
    }

    #[test]
    fn a_missing_frame_does_not_stall_measured_sampling() {
        let mut tick = 0u64;
        assert!(take_measured_sample(0, &mut tick, 24.0));
        assert!(take_measured_sample(9, &mut tick, 24.0));
        assert!(!take_measured_sample(10, &mut tick, 24.0));
        assert!(take_measured_sample(14, &mut tick, 24.0));
    }
}
