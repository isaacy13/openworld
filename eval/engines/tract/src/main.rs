//! tract runner for engines.py: same inputs, same output files, same timing fields.
//! Usage: tract-bench <models> <inputs> <out> <threads>

use std::path::Path;
use std::time::Instant;
use tract_onnx::prelude::*;

const SFACE_N: usize = 300;
const YUNET_N: usize = 30;
const SIDE: usize = 640;
const WARMUP: usize = 5;

fn read_f32(path: &Path) -> Vec<f32> {
    std::fs::read(path).unwrap().chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap())).collect()
}

fn write_f32(path: &Path, data: &[f32]) {
    std::fs::write(path, data.iter().flat_map(|v| v.to_le_bytes()).collect::<Vec<u8>>()).unwrap();
}

type Plan = Arc<TypedRunnableModel>;

fn load(path: &Path, side: usize) -> (Vec<String>, Plan) {
    let model = tract_onnx::onnx().model_for_path(path).unwrap().with_input_fact(0, f32::fact([1, 3, side, side]).into()).unwrap();
    // The ONNX output names, in output order, before optimization renames nodes.
    let names = model.output_outlets().unwrap().iter().map(|o| model.outlet_label(*o).unwrap().to_string()).collect();
    (names, model.into_optimized().unwrap().into_runnable().unwrap())
}

fn timed(plan: &Plan, input: &[f32], n: usize, side: usize) -> (Vec<Vec<Vec<f32>>>, serde_json::Value) {
    let one = 3 * side * side;
    // One state, reused like a session.
    let mut state = plan.spawn().unwrap();
    let mut run = |i: usize| {
        let t = Tensor::from_shape(&[1, 3, side, side], &input[i * one..(i + 1) * one]).unwrap();
        state
            .run(tvec!(t.into()))
            .unwrap()
            .iter()
            .map(|v| v.to_plain_array_view::<f32>().unwrap().iter().copied().collect::<Vec<f32>>())
            .collect::<Vec<_>>()
    };
    for i in 0..WARMUP {
        run(i);
    }
    let mut outs = Vec::new();
    let mut ms = Vec::new();
    for i in 0..n {
        let start = Instant::now();
        outs.push(run(i));
        ms.push(start.elapsed().as_secs_f64() * 1e3);
    }
    let mean = ms.iter().sum::<f64>() / n as f64;
    let mut sorted = ms.clone();
    sorted.sort_by(f64::total_cmp);
    let median = if n % 2 == 1 { sorted[n / 2] } else { (sorted[n / 2 - 1] + sorted[n / 2]) / 2.0 };
    (outs, serde_json::json!({"median_ms": median, "mean_ms": mean, "n": n}))
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let (models, inputs, out) = (Path::new(&args[1]), Path::new(&args[2]), Path::new(&args[3]));
    let threads: usize = args[4].parse().unwrap();
    std::fs::create_dir_all(out).unwrap();
    if threads > 1 {
        tract_linalg::multithread::set_default_executor(tract_linalg::multithread::Executor::multithread(threads));
    }

    let (_, sface) = load(&models.join("face_recognition_sface_2021dec.onnx"), 112);
    let (outs, t_sface) = timed(&sface, &read_f32(&inputs.join("sface.f32")), SFACE_N, 112);
    write_f32(&out.join("sface.out.f32"), &outs.iter().flat_map(|o| o[0].clone()).collect::<Vec<_>>());

    let (names, yunet) = load(&models.join("face_detection_yunet_2023mar.onnx"), SIDE);
    let (outs, t_yunet) = timed(&yunet, &read_f32(&inputs.join("yunet.f32")), YUNET_N, SIDE);
    let mut lengths = serde_json::Map::new();
    for (i, name) in names.iter().enumerate() {
        lengths.insert(name.clone(), outs[0][i].len().into());
        write_f32(&out.join(format!("yunet.{name}.f32")), &outs.iter().flat_map(|o| o[i].clone()).collect::<Vec<_>>());
    }
    std::fs::write(out.join("outputs.json"), serde_json::json!({"yunet": lengths}).to_string()).unwrap();
    let timing = serde_json::json!({"engine": "tract", "threads": threads, "sface_per_face": t_sface, "yunet_per_frame_640": t_yunet});
    std::fs::write(out.join("timing.json"), timing.to_string()).unwrap();
    println!("{timing}");
}
