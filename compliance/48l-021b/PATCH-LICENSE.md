# Saturnus v0.12.1 upstream grant and private patch

**Decision.** Upstream-controlled Saturnus source is available under MIT. Jan Olsen approved MIT for the original private-control changes he controls. Earlier GPL-3.0-only permissions continue. Other parties' rights in the patch, if present, remain governed by their own grants. Engine data and runtime components need separate assessment. [Local MIT notice](../../notices/saturnus/48LINK-MODIFICATIONS.md) · [Project copyright schedule](../../COPYRIGHT.md)

## What was verified

The official GitHub tag API returned a commit object for `v0.12.1`, SHA `ab218530aaea10bd4b25ecb3ca60e892d0dd9544`. Its Git tree is `688850e89d510caf46fe8654087fdc7db2e7d9f1`. The preserved upstream checkout passed `git fsck --full`; its working tree had zero changed or untracked files. Offline verification of the signed stock release archive succeeded using the retained GitHub build attestation and trust root, constrained to that source digest, tag, repository and release workflow. The private binary is a downstream build with its own digest. [Tag API](https://api.github.com/repos/ractive/saturnus/git/ref/tags/v0.12.1) · [Pinned source](https://github.com/ractive/saturnus/tree/ab218530aaea10bd4b25ecb3ca60e892d0dd9544) · [Attestation procedure](../../SATURNUS-TRIAL.md)

| Record | Bytes | SHA-256 |
| --- | ---: | --- |
| Upstream `LICENSE` | 1,198 | `af69b1c23bc6996a378e8e2eb27cf956a45ecaec5e59862c1a9ec49358768086` |
| Upstream `AI_NOTICE` | 489 | `c07aa79c0d4aee91ef00fb4ef09e057d9af064ddc48685760d2a7ec1c4f4fa09` |

Both notices fetched over HTTPS at the pinned commit matched the pristine checkout, modified checkout, private binary's accompanying notices, and the project's `notices/saturnus/` copies. The MIT notice identifies James Bergamin (2026) and credits AI-assisted contributions under human supervision. Retain the complete copyright, permission and warranty text in copies or substantial portions, together with the AI notice referenced by the license. The AI notice explains the upstream treatment of copyrightable and uncopyrightable portions. Neither notice identifies a downstream patch author or grants rights controlled by unrelated third parties. [Upstream LICENSE](https://raw.githubusercontent.com/ractive/saturnus/ab218530aaea10bd4b25ecb3ca60e892d0dd9544/LICENSE) · [Upstream AI notice](https://raw.githubusercontent.com/ractive/saturnus/ab218530aaea10bd4b25ecb3ca60e892d0dd9544/AI_NOTICE) · [OSI MIT text](https://opensource.org/license/mit)

## Reproducible patch

Patch SHA-256 is `77ef60415b0dd6ade8c6833699b5200a5904f29dc6961fdea4be52ef940194a6`. Five upstream paths changed and two were added. In a fresh temporary directory, the five original files were read from the pinned Git object database, then `git apply --check` and `git apply` both succeeded. All seven outputs matched the retained private working files byte for byte. The original source, both existing executables and the patch were read-only inputs. [Patch](../../tools/saturnus/saturnus-v0.12.1-private-control.patch) · [Build instructions](../../SATURNUS-PRIVATE-CONTROL.md)

| Resulting path | SHA-256 |
| --- | --- |
| `Cargo.lock` | `32365a62c1a59f89dd504fedc9c1268d466d653b940c25bf78be2a593448d32d` |
| `README.md` | `a361ca21e8546001f3e1226710b23bf925aa5b5633088ebb34c94e685f592390` |
| `crates/saturnus-cli/Cargo.toml` | `da6587d238c431e3f7a87182321d7413ca394df93ddffcd4ede6e00cf0541dd6` |
| `crates/saturnus-cli/src/control/mod.rs` | `acd32fa56ec08fd0228dff0619bf080b583841ced6383f5223a502f17ecde128` |
| `crates/saturnus-cli/src/main.rs` | `9ddf051d4fd364cbb04316a1583db3897c8d93a67922aab5724ca497dca6e3ce` |
| `crates/saturnus-cli/src/control/private.rs` | `1506a4f7a4e23fca62fd22d063ed1f1cf48d1b5d7cc88c5c357ac8a38e0dfccd` |
| `crates/saturnus-cli/tests/private_control.rs` | `59abdea502cc1d5414b5f82a07bd1566651c171c049d45d19e6fa418c3a07797` |

The installed stock executable still hashes to `29d932785acfbed7388e8eb979619fe965658a1a0d050e76ccbc831260115ebb`. The verified modified executable still hashes to `f440f992370cb419a268ffd069f053fe5847f5ad026b5d926f87841a634294e9`.

## Scope of the owner's clarification

Jan Olsen owns 48Link as a private project. His direct permission covers the original changes he can license. See the [copyright schedule](../../COPYRIGHT.md).

For distribution, retain the two upstream texts and the separate scoped MIT notice for original additions, with the exact source and patch identities. The five patch preimages and the MIT/AI notices were exported from the pinned tree for the source-only replay kit. GNU patch with zero fuzz applied the digest-verified patch to a temporary copy and all seven postimage digests matched. The upstream README contains external links and short functional examples. The replay kit contains no referenced images, manuals, ROMs, datasets or Rust dependencies. [Replay instructions and original input checksums](../../tools/saturnus/upstream-patch-inputs/PROVENANCE.md)

Any additional author or outside material identified in a future change requires a suitable permission or replacement for that contribution. The scoped MIT grant for this patch does not license HP data, Rust crates, or externally owned material. Existing GPL recipient permissions continue under their terms. [GPLv3 §§2 and 10](https://opensource.org/license/gpl-3.0)

## Reduced GX adapter

The requested downstream MIT terms also cover the original 48L-021B adapter within Jan Olsen’s authority. It uses the six-crate minimized source tree with manifest SHA-256 `0fbfa23edcfb121e11849a7398441fe45ac1c3516beca324f04e9f30d831156b`. This is a new local integration change commissioned in this task. The historic seven-file patch retains its own identity, and the original upstream and Rust dependency licenses continue to apply to their material. [Local MIT notice](../../notices/saturnus/48LINK-MODIFICATIONS.md) · [Retained source manifest](../../engine/saturnus-gx.sha256) · [Data and source audit](SOURCE-CONSTANTS.md)
