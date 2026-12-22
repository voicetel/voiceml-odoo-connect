# Scripts

## Updating the bundled RTC SDKs

`update-voiceml-rtc.sh` vendor-pins the browser bundles for VoiceML RTC and Twilio
Voice. Usage:

```bash
bash scripts/update-voiceml-rtc.sh --update twilio
bash scripts/update-voiceml-rtc.sh --verify twilio
```

### Integrity trust boundary

The script compares the downloaded npm tarball with the `dist.integrity` value that the
same npm registry response advertises. That catches a corrupted, truncated or mismatched
download and confirms that the vendored files match the published npm release
(`--verify`). It is **not** an independent supply-chain signature: a party able to forge
the registry metadata could also forge the integrity value. Pin the reviewed commit
after checking the upstream release notes and diff; do not treat a green check as proof
of publisher authenticity.
