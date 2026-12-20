//! Linux control over a single inherited Unix socket pair. The parent creates
//! the pair before exec; this code never creates a socket or opens an address.

use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::fd::RawFd;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{SyncSender, channel};
use std::time::Duration;

use anyhow::{Context, Result, ensure};
use nix::fcntl::{FcntlArg, FdFlag, fcntl};
use nix::sys::socket::{self, MsgFlags, SockType, UnixAddr, sockopt};
use nix::sys::time::{TimeVal, TimeValLike};
use serde::Deserialize;
use serde_json::{Value, json};

use saturnus_drive::runner::{PROTOCOL, Request, Ticket};

const MAX_FRAME: usize = 1024;
const REPLY_TIMEOUT: Duration = Duration::from_secs(3);

/// A validated borrowed launch descriptor. The launching process passes it
/// through exec and the OS closes it on exit. No other component owns it.
#[derive(Debug)]
pub struct Endpoint(RawFd);

impl Endpoint {
    pub fn inherited(fd: RawFd) -> Result<Self> {
        ensure!(
            fd >= 3,
            "control fd must be separate from stdin/stdout/stderr"
        );
        let local: UnixAddr =
            socket::getsockname(fd).context("expected an inherited Unix socket")?;
        let peer: UnixAddr =
            socket::getpeername(fd).context("expected a connected Unix socket pair")?;
        ensure!(
            local.is_unnamed()
                && peer.is_unnamed()
                && socket::getsockopt(fd, sockopt::SockType)? == SockType::Stream,
            "control fd must be an unnamed AF_UNIX stream socket pair"
        );
        let cred = socket::getsockopt(fd, sockopt::PeerCredentials)?;
        ensure!(
            cred.uid() == nix::unistd::geteuid().as_raw(),
            "control peer has a different user"
        );
        // Only the engine should inherit the descriptor, even if a future
        // diagnostic runs another executable.
        let flags = FdFlag::from_bits_truncate(fcntl(fd, FcntlArg::F_GETFD)?);
        fcntl(fd, FcntlArg::F_SETFD(flags | FdFlag::FD_CLOEXEC))?;
        socket::setsockopt(fd, sockopt::SendTimeout, &TimeVal::seconds(3))?;
        Ok(Self(fd))
    }
}

impl Read for &Endpoint {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        socket::recv(self.0, buf, MsgFlags::empty()).map_err(Into::into)
    }
}

impl Write for &Endpoint {
    fn write(&mut self, buf: &[u8]) -> io::Result<usize> {
        socket::send(self.0, buf, MsgFlags::MSG_NOSIGNAL).map_err(Into::into)
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

#[derive(Debug, Deserialize)]
#[serde(tag = "op", rename_all = "camelCase", deny_unknown_fields)]
enum Command {
    Screen {},
    Status {},
    KeyDown { key: String },
    KeyUp { key: String },
    Shutdown {},
}

impl Command {
    fn message(&self) -> Option<Value> {
        Some(match self {
            Self::Screen {} => json!({"cmd":"screen", "v":PROTOCOL}),
            Self::Status {} => json!({"cmd":"info", "v":PROTOCOL}),
            Self::KeyDown { key } => json!({"cmd":"keyDown", "v":PROTOCOL, "key":key}),
            Self::KeyUp { key } => json!({"cmd":"keyUp", "v":PROTOCOL, "key":key}),
            Self::Shutdown {} => return None,
        })
    }
}

/// Accept a whole newline-terminated JSON frame; partial EOF and oversize
/// frames end the session without executing their contents.
fn frame(reader: &mut impl BufRead) -> io::Result<Option<Vec<u8>>> {
    let mut data = Vec::new();
    reader
        .take(MAX_FRAME as u64 + 1)
        .read_until(b'\n', &mut data)?;
    if data.is_empty() {
        return Ok(None);
    }
    if data.len() > MAX_FRAME || data.last() != Some(&b'\n') {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "invalid private control frame length or terminator",
        ));
    }
    Ok(Some(data))
}

fn call(tx: &SyncSender<Request>, msg: Value) -> Result<Value, String> {
    let (reply, answer) = channel();
    let ticket = Ticket::new();
    tx.try_send(Request {
        msg,
        file: None,
        reply: Some(reply),
        ticket: Some(Arc::clone(&ticket)),
    })
    .map_err(|_| "emulator command queue is unavailable".to_string())?;
    match answer.recv_timeout(REPLY_TIMEOUT) {
        Ok(result) => result,
        Err(_) if ticket.cancel() => {
            Err("emulator command was canceled before execution".to_string())
        }
        Err(_) => Err("emulator reply unavailable; the command may already have run".to_string()),
    }
}

fn serve(endpoint: &Endpoint, tx: &SyncSender<Request>) -> io::Result<()> {
    let mut reader = BufReader::new(endpoint);
    let mut writer = endpoint;
    while let Some(data) = frame(&mut reader)? {
        let command = serde_json::from_slice::<Command>(&data);
        let shutdown = matches!(&command, Ok(Command::Shutdown {}));
        let result = match command {
            Ok(command) => command
                .message()
                .map_or(Ok(Value::Null), |msg| call(tx, msg)),
            Err(error) => Err(format!("invalid private control request: {error}")),
        };
        let reply = match result {
            Ok(value) => json!({"ok":true, "result":value}),
            Err(message) => json!({"ok":false, "error":message}),
        };
        let mut line = serde_json::to_vec(&reply)?;
        line.push(b'\n');
        writer.write_all(&line)?;
        if shutdown {
            break;
        }
    }
    Ok(())
}

/// The machine thread retains sole access to the calculator. A disconnected
/// or stalled writer feeds the same stop flag as SIGTERM, allowing --save
/// and card writeback to follow the ordinary shutdown path.
pub fn spawn(endpoint: Endpoint, tx: SyncSender<Request>, stop: Arc<AtomicBool>) -> Result<()> {
    std::thread::Builder::new()
        .name("saturnus-private-control".to_string())
        .spawn(move || {
            if let Err(e) = serve(&endpoint, &tx) {
                eprintln!("private control closed: {e}");
            }
            stop.store(true, Ordering::Relaxed);
        })
        .context("cannot start private control worker")?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn only_named_operations_and_fields_are_accepted() {
        for input in [
            r#"{"op":"screen","file":"image.png"}"#,
            r#"{"op":"run"}"#,
            r#"{"op":"keyDown"}"#,
            r#"{"op":"keyUp","key":123}"#,
            r#"{"op":"status","cmd":"poke"}"#,
            r#"{"op":"keyDown","key":"1","shift":"leftshift"}"#,
        ] {
            assert!(serde_json::from_str::<Command>(input).is_err(), "{input}");
        }
        for (input, command) in [
            (r#"{"op":"screen"}"#, "screen"),
            (r#"{"op":"status"}"#, "info"),
            (r#"{"op":"keyDown","key":"enter"}"#, "keyDown"),
            (r#"{"op":"keyUp","key":"enter"}"#, "keyUp"),
        ] {
            let msg = serde_json::from_str::<Command>(input)
                .unwrap()
                .message()
                .unwrap();
            assert_eq!(msg["v"], PROTOCOL);
            assert_eq!(msg["cmd"], command);
        }
    }

    #[test]
    fn frames_handle_coalescing_truncation_and_size_limit() {
        let mut bytes = Cursor::new(b"a\nb\n");
        assert_eq!(frame(&mut bytes).unwrap().unwrap(), b"a\n");
        assert_eq!(frame(&mut bytes).unwrap().unwrap(), b"b\n");
        assert!(frame(&mut bytes).unwrap().is_none());
        assert!(frame(&mut Cursor::new(b"{\"op\":\"shutdown\"}")).is_err());
        let mut data = vec![b'x'; MAX_FRAME];
        data[MAX_FRAME - 1] = b'\n';
        assert!(frame(&mut Cursor::new(&data)).is_ok());
        data.insert(0, b'x');
        assert!(frame(&mut Cursor::new(data)).is_err());
    }
}
