//! Data-field prefix encoding: control quoting, 8th-bit quoting and repeat counts.

use crate::codec::{ctl, tochar, unchar};

/// Prefix characters in effect for one direction.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Quoting {
    /// Control prefix (QCTL), always active.
    pub qctl: u8,
    /// 8th-bit prefix (QBIN), if negotiated.
    pub qbin: Option<u8>,
    /// Repeat prefix (REPT), if negotiated.
    pub rept: Option<u8>,
}

impl Default for Quoting {
    fn default() -> Self {
        Quoting {
            qctl: b'#',
            qbin: None,
            rept: None,
        }
    }
}

/// Longest run a single repeat sequence can describe.
const MAX_RUN: usize = 94;

/// Append the encoding of one byte (without repeat prefix).
fn encode_byte(b: u8, q: &Quoting, out: &mut Vec<u8>) {
    let mut c = b;
    if let Some(p) = q.qbin
        && c & 0x80 != 0
    {
        out.push(p);
        c &= 0x7F;
    }
    let a7 = c & 0x7F;
    if a7 < 32 || a7 == 127 {
        out.push(q.qctl);
        out.push(ctl(c));
    } else if a7 == q.qctl || Some(a7) == q.qbin || Some(a7) == q.rept {
        out.push(q.qctl);
        out.push(c);
    } else {
        out.push(c);
    }
}

/// Encode as much of `input` as fits in `max` bytes without splitting a prefixed
/// sequence. Returns (encoded, consumed_input_bytes). Consumes >= 1 byte when input is
/// non-empty and max >= 5.
pub fn encode(input: &[u8], q: &Quoting, max: usize) -> (Vec<u8>, usize) {
    let mut out = Vec::new();
    let mut seq = Vec::with_capacity(5);
    let mut i = 0;
    while i < input.len() {
        let b = input[i];
        seq.clear();
        let mut n = 1;
        if let Some(r) = q.rept {
            let run = input[i..]
                .iter()
                .take(MAX_RUN)
                .take_while(|&&x| x == b)
                .count();
            if run >= 3 {
                n = run;
                seq.push(r);
                seq.push(tochar(run as u8));
            }
        }
        encode_byte(b, q, &mut seq);
        if out.len() + seq.len() > max {
            break;
        }
        out.extend_from_slice(&seq);
        i += n;
    }
    (out, i)
}

/// Encode everything, no size limit (command packet data).
pub fn encode_all(input: &[u8], q: &Quoting) -> Vec<u8> {
    encode(input, q, usize::MAX).0
}

/// Truncated prefix sequence at end of data.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PrefixError;

impl std::fmt::Display for PrefixError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("truncated prefix sequence")
    }
}

impl std::error::Error for PrefixError {}

/// Decode a prefix-encoded data field.
pub fn decode(data: &[u8], q: &Quoting) -> Result<Vec<u8>, PrefixError> {
    let mut out = Vec::with_capacity(data.len());
    let mut it = data.iter().copied();
    while let Some(mut b) = it.next() {
        let mut n = 1;
        if let Some(r) = q.rept
            && b == r
        {
            n = usize::from(unchar(it.next().ok_or(PrefixError)?));
            b = it.next().ok_or(PrefixError)?;
        }
        let mut hi = 0;
        if let Some(p) = q.qbin
            && b == p
        {
            hi = 0x80;
            b = it.next().ok_or(PrefixError)?;
        }
        if b == q.qctl {
            b = it.next().ok_or(PrefixError)?;
            if (63..=95).contains(&(b & 0x7F)) {
                b = ctl(b);
            }
        }
        out.extend(std::iter::repeat_n(b | hi, n));
    }
    Ok(out)
}

