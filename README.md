# eharness-catalog (OSS)

Public catalog source for the eharness OSS storefront: skills and plugins
packaged as OCI artifacts, plus the digest index the installer consumes.

## Layout

- `platform/skills/<name>` — skill sources (`SKILL.md` with frontmatter):
  deslop, docs-diataxis, humanizer, humanizer-ru, iac-security-review,
  record-skill.
- `platform/plugins/<name>` — plugin sources (`.claude-plugin/plugin.json`):
  scaffold, superpowers, agent-run-metrics (host-neutral: the push URL is
  used verbatim and tenant routing is done by the receiving gateway from
  the JWT; the plugin reads the grant store written by `sso-login` and
  picks up a re-login on the next push).
- `digests.txt` — `<key>\t<oci-ref>@sha256:<hex>` per artifact; the installer
  mirrors each artifact to the site registry by digest.

## How it is used

This repository is data: the digest index, the packaged artifacts and their
metadata. It carries no publishing logic of its own — the publishing logic
lives in saas_agent, which reads this tree. A future public CI would run that
shared saas_agent module, not a script kept here.

The installer takes this repository as the catalog content source: it checks
compatibility (`digests.txt` at root), mirrors every artifact from
`digests.txt` to the site registry, and registers the releases in the
storefront.

## How it is updated

Publishing is controlled: artifacts are pushed to
`ghcr.io/eharnessai/eharness-oss/catalog/<name>`, then a commit updates the
matching lines in `digests.txt`. Reinstalling from a pinned commit yields
identical content.

## License

The repository is MIT — see `LICENSE`. The eharnessai-owned skills and
plugins record-skill, scaffold and docs-diataxis are MIT; agent-run-metrics
is eharnessai's own project but is Apache-2.0 (see its `LICENSE`).
Third-party elements and their licenses are listed in `NOTICE.md`.
