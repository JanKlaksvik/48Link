"""Reproduce the private GX-only prototype from the previously patched v0.12.1 tree."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import shutil

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("patched", type=Path)
parser.add_argument("output", type=Path)
args = parser.parse_args()
source = args.patched.resolve()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
crates = ("saturnus-cli", "saturnus-core", "saturnus-drive", "saturnus-host", "saturnus-objects", "kermit-proto")


def copy(name):
    target = out / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / name, target)


def edit(name, func):
    path = out / name
    path.write_text(func(path.read_text()))


def between(text, begin, end, substitute=""):
    start = text.index(begin)
    stop = text.index(end, start)
    return text[:start] + substitute + text[stop:]


for name in ("Cargo.toml", "Cargo.lock", "LICENSE", "AI_NOTICE"):
    copy(name)
members = ", ".join(f'"crates/{name}"' for name in crates)
edit("Cargo.toml", lambda text: between(text, "members = ", "[workspace.package]", f"members = [{members}]\n\n"))
for crate in crates:
    base = Path("crates") / crate
    for name in ("LICENSE", "Cargo.toml", "README.md"):
        copy(base/name)
    for path in sorted((source/base/"src").rglob("*.rs")):
        name = path.relative_to(source)
        rel = name.relative_to(base).as_posix()
        if crate == "saturnus-cli" and rel not in (
            "src/main.rs", "src/control/mod.rs", "src/control/private.rs", "src/serial.rs"
        ):
            continue
        if crate == "saturnus-drive" and (rel.startswith("src/loopback/") or rel=="src/fetch.rs"):
            continue
        copy(name)

edit("crates/saturnus-core/Cargo.toml", lambda s: between(s,"[[example]]","[lints]"))
edit("crates/saturnus-drive/src/lib.rs", lambda s: s.replace("pub mod fetch;\n","").replace("pub mod loopback;\n",""))
def cli_toml(text):
    text = between(text, "# The build script","[[bin]]",'include = ["/src/**", "/README.md", "/LICENSE"]\n\n')
    text = between(text, "# Inflates","serde = ")
    text = between(text, "[build-dependencies]", "[lints]")
    return text.split("# deb/rpm")[0]
edit("crates/saturnus-cli/Cargo.toml", cli_toml)
edit("crates/saturnus-host/src/typing.rs", lambda text: between(text, "/// The committed tables", "/// The methods", "/// Bulk text input is unavailable in the private key-event-only host.\nconst TABLES: [(Model, &str); 0] = [];\n\n"))
edit("crates/saturnus-host/src/menulabels.rs", lambda text: between(text.replace("use std::sync::OnceLock;\n",""), "    static TABLE:", "/// The six keys", "    None\n}\n\n"))
(out/"crates/saturnus-cli/src/control/mod.rs").write_text("pub mod private;\n")


def serial(text):
    text = text[:text.index("#[cfg(test)]")]
    text = text.replace("use std::net::{TcpListener, TcpStream};\n","").replace("ErrorKind, ","").replace("{Duration, Instant}","Duration")
    text = between(text, "/// Where the serial port goes.", "/// Most bytes")
    text = between(text, "/// Whether `addr`", "/// Options of the bridge loop.")
    text = text.replace("    /// Where the port goes.\n    pub spec: SerialSpec,\n","").replace("    Tcp(TcpStream),\n","")
    while "            Peer::Tcp(s) => {" in text:
        text = between(text, "            Peer::Tcp(s) => {", "            Peer::Stdio(")
    text = text.replace("    listener: Option<TcpListener>,\n","")
    text = between(text, "    /// The first bytes of a new TCP client,", "    /// Set by")
    text = between(text, "        let (listener, peer, endpoint)", "        let port = Self", '        let peer = Some(Peer::Stdio(stdin_reader(), Vec::new(), io::stdout()));\n')
    text = text.replace("            listener,\n","").replace("            first: None,\n","").replace("Ok((port, endpoint))", 'Ok((port, "stdio".to_string()))')
    text = between(text,"        // A new client waits", "        // One bounded read")
    text = text.replace("        let mut refused = false;\n","")
    text = between(text, "                Ok(Input::Bytes(b)) => match", "                Ok(Input::Nothing)", "                Ok(Input::Bytes(b)) => forward = b,\n")
    text = between(text, "        // A method-name prefix", "        if !forward.is_empty()")
    text = between(text, "        if refused {", "        let tx = m.serial_drain()")
    text = text.replace("            self.first = None;\n","").replace("use anyhow::{Context, Result, bail};", "use anyhow::{Context, Result};")
    return text

edit("crates/saturnus-cli/src/serial.rs", serial)
cli_main = out/"crates/saturnus-cli/src/main.rs"
old = cli_main.read_text()
new = '''//! Private HP48GX revision R engine for 48Link.
mod control;
mod serial;

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use anyhow::{Context, Result, ensure};
use clap::{Parser, Subcommand};
use saturnus_core::{Machine, Model};
use saturnus_drive::runner::{self, Runner};
use saturnus_drive::session::Session;
use saturnus_drive::script;
use saturnus_host::Emulator;
use serde_json::{Value, json};
use serial::{BridgeOptions, SerialPort, ServeHook};

const GX_R: &str = "de3a5a07b0f00640f4ba3599ea4092e9473113aad75c04bd03d3e37c059b5b33";

#[derive(Debug, Parser)]
#[command(name = "saturnus", version)]
struct Cli {
    #[command(subcommand)]
    command: Cmd,
}
#[derive(Debug, Subcommand)]
enum Cmd {
    /// Run locally supplied GX revision R firmware with private control.
    Run(Args),
}
#[derive(Debug, clap::Args)]
struct Args {
    #[arg(long, default_value = "48gx", value_parser = ["48gx"])]
    model: String,
    #[arg(long)]
    rom: PathBuf,
    #[arg(long)]
    keys: Option<PathBuf>,
    #[arg(long)]
    load: Option<PathBuf>,
    #[arg(long)]
    save: Option<PathBuf>,
    #[arg(long, value_parser = ["stdio"])]
    serial: String,
    /// Inherited unnamed Unix stream socket pair.
    #[arg(long)]
    control_fd: i32,
}
fn main() -> Result<()> {
    let Cmd::Run(args) = Cli::parse().command;
    let endpoint = control::private::Endpoint::inherited(args.control_fd)?;
    let rom = saturnus_drive::rom::load(Model::Hp48gx, &args.rom)?;
    let sha = saturnus_host::sha256::hex_digest(&rom);
    ensure!(sha == GX_R, "HP48GX revision R ROM checksum mismatch");
    let mut machine = Machine::new(Model::Hp48gx, &rom)?;
    if let Some(path) = &args.load {
        load_state(&mut machine, path)?;
    }
    let mut session = Session::new(machine, 0, false);
    if let Some(path) = &args.keys {
        let keys = script::parse(&std::fs::read_to_string(path)?)?;
        session.check_keys(&keys)?;
        for line in &keys {
            session.apply(line)?;
        }
    }
    let stop = Arc::new(AtomicBool::new(false));
    let flag = Arc::clone(&stop);
    ctrlc::set_handler(move || flag.store(true, Ordering::Relaxed))?;
    let opts = BridgeOptions { exit_on_disconnect: false, log: None, verbose: false };
    let (port, label) = SerialPort::open(&opts, Model::Hp48gx.clock_hz())?;
    eprintln!("serial bridged on {label}");
    let (tx, rx) = std::sync::mpsc::sync_channel(8);
    let mut runner = Runner::for_host(LogSink, "socketpair");
    runner.set_info(json!({
        "romSha256": sha,
        "romRevision": "R",
        "serial": label,
        "control": "socketpair",
    }));
    control::private::spawn(endpoint, tx.clone(), Arc::clone(&stop))?;
    let hook = ServeHook::new(stop, Some(port));
    let errors = hook.errors();
    runner.set_hook(Box::new(hook));
    let name = args.rom.file_name().unwrap_or_default().to_string_lossy();
    runner.start(Emulator::from_machine(session.machine), &name);
    let runner = runner.run(&rx);
    if let Some(error) = errors.lock().ok().and_then(|mut slot| slot.take()) {
        return Err(error.context("the serial bridge failed"));
    }
    let mut machine = runner.into_emulator().map(Emulator::into_machine)
        .context("the calculator stopped unexpectedly")?;
    machine.release_all_keys();
    if let Some(path) = &args.save {
        save_state(&machine, path)?;
    }
    Ok(())
}
'''
new += old[old.index("/// Events of the machine"):old.index("/// Serve the serial port (`spec`)")]
new += old[old.index("fn load_state("):old.index("/// Insert the card image")]
cli_main.write_text(new)

# The 48Link panel draws its own case and keys. Drop every upstream model
# illustration. The private keyDown/keyUp protocol uses the electrical key
# layout; it does not depend on the high-level text or visual skin services.
skin_base = out/"crates/saturnus-host/src/skins"
for name in skin_base.iterdir():
    if name.name != "mod.rs":
        name.unlink()
def typing_shape(source):
    start = source.rindex("#[derive", 0, source.index("pub struct Typing"))
    stop = source.index("/// The typing rules")
    return "//! Type retained for the host key queue. 48Link sends physical key events.\n" + source[start:stop]
edit("crates/saturnus-host/src/skins/mod.rs", typing_shape)
edit("crates/saturnus-host/src/host.rs", lambda s: s.replace("use crate::skins::{self, Typing};", "use crate::skins::Typing;").replace("typing: skins::typing(model)", "typing: None").replace("letters: skins::letters(model)", "letters: Vec::new()"))
edit("crates/saturnus-host/src/romid.rs", lambda s: s.replace("crate::skins::skin(m).is_some()", "m == Model::Hp48gx"))
def only_keys(s):
    start = s.index("    fn handle(")
    between_fn = s.index("        // The user's own keys", start)
    final = s.index("            C::KeyUpAll => ", between_fn)
    keys = s[s.index("            C::KeyDown =>", between_fn):final]
    return s[:between_fn].replace("bytes: Option<Vec<u8>>,\n        reply: Option<u64>,\n    ) -> Result<Answer>", "_bytes: Option<Vec<u8>>,\n        _reply: Option<u64>,\n    ) -> Result<Answer>") + '''        use CommandKind as C;
        let kind: CommandKind = cmd.parse()?;
        if matches!(kind, C::KeyDown) {
            self.recover = None;
        }
        Ok(match kind {
''' + keys + '''            _ => return Err(format!("unavailable private command {cmd:?}").into()),
''' + s[s.index("        })",s.index("| C::Leave =>",final)):]
edit("crates/saturnus-host/src/protocol/mod.rs", only_keys)
drive = "crates/saturnus-drive/"
edit(drive+"src/lib.rs", lambda s: s.replace("pub mod screen;\n",""))
(out/(drive+"src/screen.rs")).unlink()
edit(drive+"src/runner.rs", lambda s: between(s, '        if msg.get("png")', '        let range = m.model().contrast_range()').replace('fn screen(&mut self, msg: &Value)', 'fn screen(&mut self, _msg: &Value)'))
edit(drive+"Cargo.toml", lambda s: between(s, "# The loopback servers", "# The protocol"))
# Existing upstream test crates are outside the build. Remove their private
# captures and inline test buffers from the source selection, keeping the
# 48Link private-control protocol tests.
def strip_tests(s):
    pattern = r"^#\[cfg\(test\)\]\n(?:#\[[^\n]*\]\n)*mod (?:tests|server_trace_tests|trace_tests)(?:;\n| \{\n[\s\S]*?^\}\n)"
    return re.sub(pattern,"",s,flags=re.MULTILINE)
for path in sorted((out/"crates").rglob("*.rs")):
    if path.name in ("tests.rs", "trace_tests.rs", "server_trace_tests.rs"):
        path.unlink()
    elif path.relative_to(out).as_posix() != "crates/saturnus-cli/src/control/private.rs":
        path.write_text(strip_tests(path.read_text()))

# Cargo originally pruned the patched workspace lock using the exact offline
# resolver. Replaying a release uses that retained minimized lock directly.
evidence = Path(__file__).resolve().parent
shutil.copyfile(evidence.parent / "saturnus-gx/Cargo.lock", out / "Cargo.lock")
with (evidence / "DERIVATION.tsv").open(newline="", encoding="utf-8") as ledger:
    rows = list(csv.DictReader(ledger, delimiter="\t"))
expected = {row["path"] for row in rows}
actual = {file.relative_to(out).as_posix() for file in out.rglob("*") if file.is_file()}
if actual != expected:
    raise SystemExit("Source file allowlist mismatch")
for row in rows:
    name = row["path"]
    if (sha256((source/name).read_bytes()).hexdigest() != row["after_private_patch_sha256"] or
            sha256((out/name).read_bytes()).hexdigest() != row["gx_sha256"]):
        raise SystemExit(f"Source derivation failed for {name}")
