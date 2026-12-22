# Scripts

## Updating the bundled RTC SDKs

`update-voiceml-rtc.sh` vendor-pins the browser bundles for VoiceML RTC and Twilio
Voice. Usage:

```bash
bash scripts/update-voiceml-rtc.sh --update twilio
bash scripts/update-voiceml-rtc.sh --verify twilio
```

`--update` also rewrites `SDK_VERSION` in the provider's loader; `--check` and
`--verify` fail when it differs from the bundled `VERSION`.

### Integrity trust boundary

The script compares the downloaded npm tarball with the `dist.integrity` value that the
same npm registry response advertises. That catches a corrupted, truncated or mismatched
download and confirms that the vendored files match the published npm release
(`--verify`). It is **not** an independent supply-chain signature: a party able to forge
the registry metadata could also forge the integrity value. Pin the reviewed commit
after checking the upstream release notes and diff; do not treat a green check as proof
of publisher authenticity.

## Taking the screenshots again

`screenshots/run.sh` takes the pictures of
[`docs/screenshots.md`](../docs/screenshots.md) and writes them to `docs/images`. It
needs Docker and the browser-test image:

```bash
docker build -t voiceml-odoo:test docker/odoo
docker build --build-arg BASE=voiceml-odoo:test -t voiceml-odoo:test-chrome docker/odoo-test
bash scripts/screenshots/run.sh                 # all of them
bash scripts/screenshots/run.sh call-log menu   # only these
```

It installs the modules in a throwaway database, fills it with the fictional data of
`screenshots/seed.py`, and drives headless Chrome with `screenshots/capture.py`. The
containers are on an internal Docker network and cannot reach a provider; the browser
phone runs on the module's own simulated phone. Look at every picture before you commit
it, and keep the data fictional: made-up names, 555-0100 to 555-0199 numbers and
`example.com` addresses.

## Documentation single-home check

`check_docs_single_home.py` keeps release-note headings ("Upgrading to …" and "After
upgrading to …") in `docs/upgrading.md` and test totals ("<count> Odoo tests" and
browser or relay totals) in `docs/development.md`, so other pages link instead of
repeating numbers that drift. The `docs-single-home` pre-commit hook runs it over the
repository on every commit (`always_run`, no file arguments), and CI runs its unit
tests. Run both by hand from anywhere:

```bash
python3 scripts/check_docs_single_home.py
python3 scripts/test_check_docs_single_home.py
```
