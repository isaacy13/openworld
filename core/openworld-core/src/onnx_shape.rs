// SPDX-License-Identifier: Apache-2.0

//! Sets a detector's declared input size, and nothing else.
//!
//! YuNet and SCRFD are convolutions all the way through, but their files
//! declare one square input (640 x 640). Read that way, a 16:9 frame wastes
//! almost half the square on padding, and a larger frame needs several
//! overlapping squares. The same weights read a frame at its own shape in one
//! pass when the declared size is the frame's.
//!
//! The bytes are edited after their SHA-256 was checked, and the edit is
//! narrow: the height and width of the one image input, the declared shapes of
//! the outputs, and the shape notes ONNX keeps for values in between. Every
//! node and every weight is copied byte for byte. `onnx_exec` then runs the
//! edited model beside the pinned one on the same picture and keeps it only
//! when the outputs agree; otherwise the scan reads squares as before.

/// The ONNX field numbers on the way to an input's shape (onnx.proto).
mod field {
    pub const MODEL_GRAPH: u64 = 7;
    pub const GRAPH_INITIALIZER: u64 = 5;
    pub const GRAPH_INPUT: u64 = 11;
    pub const GRAPH_OUTPUT: u64 = 12;
    pub const GRAPH_VALUE_INFO: u64 = 13;
    pub const TENSOR_NAME: u64 = 8;
    pub const VALUE_NAME: u64 = 1;
    pub const VALUE_TYPE: u64 = 2;
    pub const TYPE_TENSOR: u64 = 1;
    pub const TENSOR_SHAPE: u64 = 2;
    pub const SHAPE_DIM: u64 = 1;
    pub const DIM_VALUE: u64 = 1;
    pub const DIM_PARAM: u64 = 2;
}

/// What to do with one length-delimited field while a message is copied.
enum Edit {
    Keep,
    Drop,
    Replace(Vec<u8>),
}

fn varint(bytes: &mut &[u8]) -> Option<u64> {
    let mut value = 0u64;
    for shift in (0..64).step_by(7) {
        let (&byte, rest) = bytes.split_first()?;
        *bytes = rest;
        value |= u64::from(byte & 0x7f) << shift;
        if byte & 0x80 == 0 {
            return Some(value);
        }
    }
    None
}

fn put_varint(out: &mut Vec<u8>, mut value: u64) {
    while value >= 0x80 {
        out.push(value as u8 | 0x80);
        value >>= 7;
    }
    out.push(value as u8);
}

fn put_bytes(out: &mut Vec<u8>, number: u64, body: &[u8]) {
    put_varint(out, number << 3 | 2);
    put_varint(out, body.len() as u64);
    out.extend_from_slice(body);
}

/// Copies a message. Each length-delimited field goes to `each`, which keeps,
/// drops, or replaces it; every other field is copied as it is. `None` when
/// the bytes are not a message this can read, or `each` gives up.
fn edit(mut bytes: &[u8], each: &mut dyn FnMut(u64, &[u8]) -> Option<Edit>) -> Option<Vec<u8>> {
    let mut out = Vec::with_capacity(bytes.len());
    while !bytes.is_empty() {
        let start = bytes;
        let key = varint(&mut bytes)?;
        match key & 7 {
            0 => {
                varint(&mut bytes)?;
            }
            1 => bytes = bytes.get(8..)?,
            5 => bytes = bytes.get(4..)?,
            2 => {
                let len = usize::try_from(varint(&mut bytes)?).ok()?;
                let body = bytes.get(..len)?;
                bytes = &bytes[len..];
                match each(key >> 3, body)? {
                    Edit::Keep => {}
                    Edit::Drop => continue,
                    Edit::Replace(new) => {
                        put_bytes(&mut out, key >> 3, &new);
                        continue;
                    }
                }
            }
            _ => return None,
        }
        out.extend_from_slice(&start[..start.len() - bytes.len()]);
    }
    Some(out)
}

/// The first length-delimited field `number` of a message.
fn find(bytes: &[u8], number: u64) -> Option<Vec<u8>> {
    let mut found = None;
    edit(bytes, &mut |field, body| {
        if field == number && found.is_none() {
            found = Some(body.to_vec());
        }
        Some(Edit::Keep)
    })?;
    found
}

/// A dimension's fixed size, when it has one.
fn dim_value(mut dim: &[u8]) -> Option<u64> {
    let mut value = None;
    while !dim.is_empty() {
        let key = varint(&mut dim)?;
        match key & 7 {
            0 => {
                let v = varint(&mut dim)?;
                if key >> 3 == field::DIM_VALUE {
                    value = Some(v);
                }
            }
            2 => {
                let len = usize::try_from(varint(&mut dim)?).ok()?;
                dim = dim.get(len..)?;
            }
            _ => return None,
        }
    }
    value
}

/// An NCHW shape with its height and width set: to `size`, or to names that
/// leave them free. `None` unless it is four fixed dimensions.
fn sized_shape(shape: &[u8], size: Option<(u32, u32)>) -> Option<Vec<u8>> {
    let mut index = 0usize;
    let out = edit(shape, &mut |number, dim| {
        if number != field::SHAPE_DIM {
            return Some(Edit::Keep);
        }
        index += 1;
        // A fixed size: a negative one is written as a very large varint.
        dim_value(dim).filter(|v| (1..=u64::from(u32::MAX)).contains(v))?;
        let mut new = Vec::new();
        match (index, size) {
            (1 | 2, _) => return Some(Edit::Keep),
            (3, Some((_, h))) => {
                put_varint(&mut new, field::DIM_VALUE << 3);
                put_varint(&mut new, u64::from(h));
            }
            (4, Some((w, _))) => {
                put_varint(&mut new, field::DIM_VALUE << 3);
                put_varint(&mut new, u64::from(w));
            }
            (3, None) => put_bytes(&mut new, field::DIM_PARAM, b"height"),
            (4, None) => put_bytes(&mut new, field::DIM_PARAM, b"width"),
            _ => return None,
        }
        Some(Edit::Replace(new))
    })?;
    (index == 4).then_some(out)
}

/// A graph input or output with its tensor shape passed through `shape`.
fn value_with_shape(value: &[u8], shape: &mut dyn FnMut(&[u8]) -> Option<Edit>) -> Option<Vec<u8>> {
    edit(value, &mut |number, body| {
        if number != field::VALUE_TYPE {
            return Some(Edit::Keep);
        }
        edit(body, &mut |number, body| {
            if number != field::TYPE_TENSOR {
                return Some(Edit::Keep);
            }
            edit(body, &mut |number, body| if number == field::TENSOR_SHAPE { shape(body) } else { Some(Edit::Keep) }).map(Edit::Replace)
        })
        .map(Edit::Replace)
    })
}

/// The model with its one image input declared `size` (width, height) pixels,
/// or free when `size` is `None`. Output shapes and the notes on values in
/// between are removed, since they describe the old size; the runtime works
/// them out again. `None` when the model does not have exactly one input that
/// is a fixed four-dimension tensor: such a model is left alone.
pub fn with_input_size(model: &[u8], size: Option<(u32, u32)>) -> Option<Vec<u8>> {
    let graph = find(model, field::MODEL_GRAPH)?;
    // Old exports list weights among the inputs. Those are not the picture.
    let mut weights: Vec<Vec<u8>> = Vec::new();
    edit(&graph, &mut |number, body| {
        if number == field::GRAPH_INITIALIZER {
            weights.push(find(body, field::TENSOR_NAME).unwrap_or_default());
        }
        Some(Edit::Keep)
    })?;
    let (mut pictures, mut shapes) = (0usize, 0usize);
    let new_graph = edit(&graph, &mut |number, body| match number {
        field::GRAPH_INPUT => {
            let name = find(body, field::VALUE_NAME).unwrap_or_default();
            if weights.contains(&name) {
                return Some(Edit::Keep);
            }
            pictures += 1;
            value_with_shape(body, &mut |shape| {
                shapes += 1;
                sized_shape(shape, size).map(Edit::Replace)
            })
            .map(Edit::Replace)
        }
        field::GRAPH_OUTPUT => value_with_shape(body, &mut |_| Some(Edit::Drop)).map(Edit::Replace),
        field::GRAPH_VALUE_INFO => Some(Edit::Drop),
        _ => Some(Edit::Keep),
    })?;
    // One picture, and its shape was found and set.
    if pictures != 1 || shapes != 1 {
        return None;
    }
    let mut graphs = 0usize;
    let out = edit(model, &mut |number, _| {
        if number != field::MODEL_GRAPH {
            return Some(Edit::Keep);
        }
        graphs += 1;
        Some(Edit::Replace(new_graph.clone()))
    })?;
    (graphs == 1).then_some(out)
}

/// The fixed (height, width) the model's one image input declares. `None` when
/// it has no such input or the size is free. For engines that do not report it.
pub fn input_size(model: &[u8]) -> Option<(u64, u64)> {
    let graph = find(model, field::MODEL_GRAPH)?;
    let mut weights: Vec<Vec<u8>> = Vec::new();
    let mut pictures = Vec::new();
    edit(&graph, &mut |number, body| {
        match number {
            field::GRAPH_INITIALIZER => weights.push(find(body, field::TENSOR_NAME).unwrap_or_default()),
            field::GRAPH_INPUT => pictures.push(body.to_vec()),
            _ => {}
        }
        Some(Edit::Keep)
    })?;
    pictures.retain(|body| !weights.contains(&find(body, field::VALUE_NAME).unwrap_or_default()));
    let [picture] = pictures.as_slice() else {
        return None;
    };
    let shape = find(&find(&find(picture, field::VALUE_TYPE)?, field::TYPE_TENSOR)?, field::TENSOR_SHAPE)?;
    let mut dims = Vec::new();
    edit(&shape, &mut |number, dim| {
        if number == field::SHAPE_DIM {
            dims.push(dim_value(dim));
        }
        Some(Edit::Keep)
    })?;
    match dims.as_slice() {
        [_, _, Some(h), Some(w)] => Some((*h, *w)),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn message(fields: &[(u64, &[u8])]) -> Vec<u8> {
        let mut out = Vec::new();
        for (number, body) in fields {
            put_bytes(&mut out, *number, body);
        }
        out
    }

    fn fixed_dim(value: u64) -> Vec<u8> {
        let mut out = Vec::new();
        put_varint(&mut out, field::DIM_VALUE << 3);
        put_varint(&mut out, value);
        out
    }

    fn value_info(name: &str, dims: &[u64]) -> Vec<u8> {
        let dims: Vec<Vec<u8>> = dims.iter().map(|d| fixed_dim(*d)).collect();
        let shape = message(&dims.iter().map(|d| (field::SHAPE_DIM, d.as_slice())).collect::<Vec<_>>());
        // elem_type = 1 (float), then the shape.
        let mut tensor = vec![0x08, 0x01];
        put_bytes(&mut tensor, field::TENSOR_SHAPE, &shape);
        let kind = message(&[(field::TYPE_TENSOR, &tensor)]);
        message(&[(field::VALUE_NAME, name.as_bytes()), (field::VALUE_TYPE, &kind)])
    }

    /// The dimensions of the named graph input or output, fixed sizes as numbers.
    fn dims_of(model: &[u8], list: u64, name: &str) -> Option<Vec<String>> {
        let graph = find(model, field::MODEL_GRAPH)?;
        let mut out = None;
        edit(&graph, &mut |number, body| {
            if number == list && find(body, field::VALUE_NAME).as_deref() == Some(name.as_bytes()) {
                let shape =
                    find(body, field::VALUE_TYPE).and_then(|t| find(&t, field::TYPE_TENSOR)).and_then(|t| find(&t, field::TENSOR_SHAPE));
                let mut dims = Vec::new();
                if let Some(shape) = &shape {
                    edit(shape, &mut |_, dim| {
                        dims.push(match dim_value(dim) {
                            Some(v) => v.to_string(),
                            None => String::from_utf8_lossy(&find(dim, field::DIM_PARAM).unwrap_or_default()).to_string(),
                        });
                        Some(Edit::Keep)
                    });
                }
                out = Some(if shape.is_some() { dims } else { vec!["none".into()] });
            }
            Some(Edit::Keep)
        })?;
        out
    }

    fn model(inputs: &[Vec<u8>], weights: &[&str]) -> Vec<u8> {
        let node = message(&[(1, b"x"), (2, b"y"), (4, b"Relu")]);
        let output = value_info("y", &[1, 6400, 1]);
        let between = value_info("mid", &[1, 16, 320, 320]);
        let tensors: Vec<Vec<u8>> =
            weights.iter().map(|name| message(&[(field::TENSOR_NAME, name.as_bytes()), (9, &[1, 2, 3, 4])])).collect();
        let mut graph = message(&[(1, &node), (2, b"graph")]);
        for tensor in &tensors {
            put_bytes(&mut graph, field::GRAPH_INITIALIZER, tensor);
        }
        for input in inputs {
            put_bytes(&mut graph, field::GRAPH_INPUT, input);
        }
        put_bytes(&mut graph, field::GRAPH_OUTPUT, &output);
        put_bytes(&mut graph, field::GRAPH_VALUE_INFO, &between);
        // ir_version = 7 before the graph, a producer name after it.
        let mut out = vec![0x08, 0x07];
        put_bytes(&mut out, field::MODEL_GRAPH, &graph);
        put_bytes(&mut out, 2, b"test");
        out
    }

    #[test]
    fn only_the_picture_size_changes() {
        let pinned = model(&[value_info("w0", &[16, 3, 3, 3]), value_info("x", &[1, 3, 640, 640])], &["w0"]);
        let sized = with_input_size(&pinned, Some((960, 544))).unwrap();
        assert_eq!(dims_of(&sized, field::GRAPH_INPUT, "x").unwrap(), ["1", "3", "544", "960"]);
        // A weight listed as an input keeps its shape.
        assert_eq!(dims_of(&sized, field::GRAPH_INPUT, "w0").unwrap(), ["16", "3", "3", "3"]);
        assert_eq!(dims_of(&sized, field::GRAPH_OUTPUT, "y").unwrap(), ["none"]);
        assert_eq!(dims_of(&sized, field::GRAPH_VALUE_INFO, "mid"), None);
        let free = with_input_size(&pinned, None).unwrap();
        assert_eq!(dims_of(&free, field::GRAPH_INPUT, "x").unwrap(), ["1", "3", "height", "width"]);
        // The node and the weight are in the new graph byte for byte, and so is what surrounds the graph.
        let graph = find(&free, field::MODEL_GRAPH).unwrap();
        assert_eq!(find(&graph, 1).unwrap(), message(&[(1, b"x"), (2, b"y"), (4, b"Relu")]));
        assert_eq!(find(&graph, field::GRAPH_INITIALIZER).unwrap(), message(&[(field::TENSOR_NAME, b"w0"), (9, &[1, 2, 3, 4])]));
        assert!(free.starts_with(&[0x08, 0x07]) && free.ends_with(b"test"));
    }

    #[test]
    fn a_model_that_is_not_one_fixed_picture_is_left_alone() {
        let two = model(&[value_info("x", &[1, 3, 640, 640]), value_info("x2", &[1, 3, 640, 640])], &[]);
        assert!(with_input_size(&two, None).is_none());
        let flat = model(&[value_info("x", &[1, 128])], &[]);
        assert!(with_input_size(&flat, None).is_none());
        let none = model(&[], &[]);
        assert!(with_input_size(&none, None).is_none());
        // Already free: the size is a name, not a number.
        let free = with_input_size(&model(&[value_info("x", &[1, 3, 640, 640])], &[]), None).unwrap();
        assert!(with_input_size(&free, Some((320, 320))).is_none());
        // No shape at all, and a size that is not a size.
        let shapeless = message(&[(field::VALUE_NAME, b"x"), (field::VALUE_TYPE, &message(&[(field::TYPE_TENSOR, &[0x08, 0x01])]))]);
        assert!(with_input_size(&model(&[shapeless], &[]), None).is_none());
        let negative = model(&[value_info("x", &[1, 3, u64::MAX, 640])], &[]);
        assert!(with_input_size(&negative, None).is_none());
        assert!(with_input_size(b"\xff\xff\xff", None).is_none());
        assert!(with_input_size(&[], None).is_none());
    }

    #[test]
    fn the_declared_picture_size_is_read() {
        let pinned = model(&[value_info("w0", &[16, 3, 3, 3]), value_info("x", &[1, 3, 480, 640])], &["w0"]);
        assert_eq!(input_size(&pinned), Some((480, 640)));
        assert_eq!(input_size(&with_input_size(&pinned, Some((960, 544))).unwrap()), Some((544, 960)));
        assert_eq!(input_size(&with_input_size(&pinned, None).unwrap()), None);
        assert_eq!(input_size(&model(&[value_info("x", &[1, 128])], &[])), None);
        assert_eq!(input_size(&model(&[value_info("x", &[1, 3, 64, 64]), value_info("x2", &[1, 3, 64, 64])], &[])), None);
        assert_eq!(input_size(b"\xff\xff\xff"), None);
    }

    #[test]
    fn varints_round_trip() {
        for value in [0u64, 1, 127, 128, 640, 300_000, u64::MAX] {
            let mut bytes = Vec::new();
            put_varint(&mut bytes, value);
            let mut rest = bytes.as_slice();
            assert_eq!(varint(&mut rest), Some(value));
            assert!(rest.is_empty());
        }
    }
}
