//! Packet framing: character transforms, block checks, packet encoding and the
//! byte-stream deframer.

/// Start-of-header byte that begins every packet.
pub const SOH: u8 = 0x01;
/// Carriage return, the default end-of-line byte.
pub const CR: u8 = 0x0D;
/// Largest LEN value a (short) packet can carry: `tochar(94)` is `~`.
pub const MAX_LEN: usize = 94;

/// Turn a small number (0..=94) into a printable character.
pub const fn tochar(x: u8) -> u8 {
    x.wrapping_add(32)
}

/// Inverse of [`tochar`].
pub const fn unchar(x: u8) -> u8 {
    x.wrapping_sub(32)
}

/// Toggle bit 6, mapping control characters to printable ones and back.
pub const fn ctl(x: u8) -> u8 {
    x ^ 64
}

/// Block check type.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
#[non_exhaustive]
pub enum BlockCheck {
    /// Single-character arithmetic checksum.
    Type1,
    /// Two-character 12-bit checksum.
    Type2,
    /// Three-character CRC-16/KERMIT.
    #[default]
    Type3,
}

impl BlockCheck {
    /// Number of check characters on the wire (1, 2 or 3).
    #[allow(clippy::len_without_is_empty)]
    pub fn len(self) -> usize {
        match self {
            BlockCheck::Type1 => 1,
            BlockCheck::Type2 => 2,
            BlockCheck::Type3 => 3,
        }
    }

    /// Parse the CHKT Send-Init field (`b'1'`, `b'2'`, `b'3'`).
    pub fn from_char(c: u8) -> Option<Self> {
        match c {
            b'1' => Some(BlockCheck::Type1),
            b'2' => Some(BlockCheck::Type2),
            b'3' => Some(BlockCheck::Type3),
            _ => None,
        }
    }

    /// The CHKT Send-Init field for this check type.
    pub fn to_char(self) -> u8 {
        match self {
            BlockCheck::Type1 => b'1',
            BlockCheck::Type2 => b'2',
            BlockCheck::Type3 => b'3',
        }
    }

    /// Compute the check characters over `body` (LEN through the end of DATA).
    pub fn compute(self, body: &[u8]) -> Vec<u8> {
        match self {
            BlockCheck::Type1 => {
                let s: u32 = body.iter().map(|&b| u32::from(b)).sum();
                vec![tochar(((s + ((s & 192) >> 6)) & 63) as u8)]
            }
            BlockCheck::Type2 => {
                let s: u32 = body.iter().map(|&b| u32::from(b)).sum::<u32>() & 0xFFF;
                vec![tochar(((s >> 6) & 63) as u8), tochar((s & 63) as u8)]
            }
            BlockCheck::Type3 => {
                let crc = crc16(body);
                vec![
                    tochar(((crc >> 12) & 15) as u8),
                    tochar(((crc >> 6) & 63) as u8),
                    tochar((crc & 63) as u8),
                ]
            }
        }
    }
}

/// CRC-16/KERMIT (init 0) as used by the type 3 block check.
pub fn crc16(body: &[u8]) -> u16 {
    let mut crc: u16 = 0;
    for &b in body {
        let b = u16::from(b);
        crc = (crc >> 4) ^ (((crc ^ b) & 15) * 0x1081);
        crc = (crc >> 4) ^ (((crc ^ (b >> 4)) & 15) * 0x1081);
    }
    crc
}

/// One packet; `data` is the already prefix-encoded data field.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Packet {
    /// Sequence number, 0..=63.
    pub seq: u8,
    /// Packet type, e.g. `b'D'`.
    pub kind: u8,
    /// Encoded data field.
    pub data: Vec<u8>,
}

impl Packet {
    /// Build a packet; `seq` is stored modulo 64.
    pub fn new(seq: u8, kind: u8, data: Vec<u8>) -> Self {
        Packet {
            seq: seq % 64,
            kind,
            data,
        }
    }

    /// Longest data field that fits in a packet whose LEN may be at most
    /// `maxl` (capped at [`MAX_LEN`]) with block check `check`.
    pub fn max_data(maxl: usize, check: BlockCheck) -> usize {
        maxl.min(MAX_LEN).saturating_sub(2 + check.len())
    }

    /// NPAD x PADC, SOH, LEN, SEQ, TYPE, DATA, CHECK, EOL.
    ///
    /// Fails if the data field does not fit in a (short) packet:
    /// `data.len()` must be at most `Packet::max_data(MAX_LEN, check)`.
    pub fn encode(&self, check: BlockCheck, framing: &Framing) -> Result<Vec<u8>, EncodeError> {
        let max = Packet::max_data(MAX_LEN, check);
        if self.data.len() > max {
            return Err(EncodeError {
                len: self.data.len(),
                max,
            });
        }
        Ok(self.wire(check, framing))
    }

    /// [`Packet::encode`] for data the caller has already fitted (the
    /// client sizes every data field with [`Packet::max_data`]). Should the
    /// invariant break, LEN saturates at `~` rather than wrapping into a
    /// different, valid-looking length.
    pub(crate) fn wire(&self, check: BlockCheck, framing: &Framing) -> Vec<u8> {
        let len = 2 + self.data.len() + check.len();
        debug_assert!(
            len <= MAX_LEN,
            "packet data too long: LEN {len} exceeds {MAX_LEN}"
        );
        let len_char = u8::try_from(len.min(MAX_LEN)).map_or(tochar(94), tochar);
        let mut out = Vec::with_capacity(usize::from(framing.npad) + len + 3);
        out.extend(std::iter::repeat_n(framing.padc, usize::from(framing.npad)));
        out.push(SOH);
        let body_start = out.len();
        out.push(len_char);
        out.push(tochar(self.seq % 64));
        out.push(self.kind);
        out.extend_from_slice(&self.data);
        let chk = check.compute(&out[body_start..]);
        out.extend_from_slice(&chk);
        out.push(framing.eol);
        out
    }
}

/// [`Packet::encode`] was given a data field that does not fit in a packet.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct EncodeError {
    /// Length of the data field.
    pub len: usize,
    /// Longest data field that fits with the block check used.
    pub max: usize,
}

impl std::fmt::Display for EncodeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(
            f,
            "packet data too long: {} bytes, at most {} fit",
            self.len, self.max
        )
    }
}

impl std::error::Error for EncodeError {}

/// What the peer asked us to put around each packet.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Framing {
    /// Number of pad bytes before each packet.
    pub npad: u8,
    /// The pad byte.
    pub padc: u8,
    /// End-of-line byte after each packet.
    pub eol: u8,
}

impl Default for Framing {
    fn default() -> Self {
        Framing {
            npad: 0,
            padc: 0,
            eol: CR,
        }
    }
}

/// Reasons a frame is rejected by [`parse_frame`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[non_exhaustive]
pub enum FrameError {
    /// LEN out of range or inconsistent with the frame size.
    BadLength,
    /// The block check does not match.
    BadCheck,
}

/// Accumulates raw input bytes and splits out complete frames.
#[derive(Debug, Default)]
pub struct Deframer {
    buf: Vec<u8>,
}

impl Deframer {
    /// Empty deframer.
    pub fn new() -> Self {
        Self::default()
    }

    /// Append received bytes.
    pub fn push(&mut self, bytes: &[u8]) {
        self.buf.extend_from_slice(bytes);
    }

    /// Next complete frame: from SOH through the last CHECK byte (EOL and anything
    /// between frames is dropped). Rules: discard bytes before the first SOH; if
    /// unchar(LEN) is < 3 or > 94, drop that SOH and rescan; if another SOH appears
    /// before the frame is complete, restart at the new SOH (all control chars are
    /// prefixed, so a bare SOH always starts a packet). Returns None if incomplete.
    ///
    /// Linear in the buffered input: the scan moves a cursor and the buffer is
    /// shifted once per call, so a long run of SOH bytes costs no more than
    /// any other noise.
    pub fn next_frame(&mut self) -> Option<Vec<u8>> {
        let mut from = 0;
        loop {
            let Some(s) = self
                .buf
                .get(from..)
                .and_then(|rest| rest.iter().position(|&b| b == SOH))
                .map(|i| from + i)
            else {
                self.buf.clear();
                return None;
            };
            let Some(&len_byte) = self.buf.get(s + 1) else {
                self.buf.drain(..s);
                return None;
            };
            let len = usize::from(unchar(len_byte));
            if !(3..=94).contains(&len) {
                from = s + 1;
                continue;
            }
            let total = 2 + len;
            let end = (s + total).min(self.buf.len());
            if let Some(j) = self.buf[s + 1..end].iter().position(|&b| b == SOH) {
                from = s + 1 + j;
                continue;
            }
            if self.buf.len() < s + total {
                self.buf.drain(..s);
                return None;
            }
            let frame = self.buf[s..s + total].to_vec();
            self.buf.drain(..s + total);
            return Some(frame);
        }
    }

    /// Drop all buffered input.
    pub fn clear(&mut self) {
        self.buf.clear();
    }
}

/// Verify the check and split a frame from [`Deframer::next_frame`].
/// `check` is used except for kind b'N': a NAK has no data, so its check length is
/// unchar(LEN) - 2 (Kermit manual p. 30) when that is 1..=3.
pub fn parse_frame(frame: &[u8], check: BlockCheck) -> Result<Packet, FrameError> {
    if frame.len() < 5 || frame[0] != SOH {
        return Err(FrameError::BadLength);
    }
    let len = usize::from(unchar(frame[1]));
    if !(3..=94).contains(&len) || frame.len() != 2 + len {
        return Err(FrameError::BadLength);
    }
    let kind = frame[3];
    let check = if kind == b'N' {
        match len - 2 {
            1 => BlockCheck::Type1,
            2 => BlockCheck::Type2,
            3 => BlockCheck::Type3,
            _ => check,
        }
    } else {
        check
    };
    let cl = check.len();
    if len < 2 + cl {
        return Err(FrameError::BadLength);
    }
    let split = frame.len() - cl;
    if check.compute(&frame[1..split]) != frame[split..] {
        return Err(FrameError::BadCheck);
    }
    Ok(Packet::new(
        unchar(frame[2]),
        kind,
        frame[4..split].to_vec(),
    ))
}

