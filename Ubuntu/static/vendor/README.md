# Offline UI dependencies

These pinned assets are served by the application, so the Windows client and Cloud console do not need a CDN for their layout, controls or icon font. The source files are unmodified. The two license files are included in their respective directories.

| Package | Files | Source |
| --- | --- | --- |
| Bootstrap 5.3.0 | `bootstrap-5.3.0/bootstrap.min.css`, `bootstrap.bundle.min.js`, `LICENSE` | [Pinned package](https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/) |
| Bootstrap Icons 1.10.0 | `bootstrap-icons-1.10.0/bootstrap-icons.css`, `fonts/bootstrap-icons.woff2`, `fonts/bootstrap-icons.woff`, `LICENSE.md` | [Pinned package](https://cdn.jsdelivr.net/npm/bootstrap-icons@1.10.0/) |

The CSS/JavaScript downloads match the SHA-384 SRI values already used by the application templates:

```text
bootstrap.min.css       sha384-9ndCyUaIbzAi2FUVXJi0CjmCapSmO7SnpJef0486qhLnuZ2cdeRhO02iuK6FUUVM
bootstrap.bundle.min.js sha384-geWF76RCwLtnZ8qwWowPQNguL3RmwHVBC9FhGdlKrxdiJJigb/j/68SIy3Te4Bkz
bootstrap-icons.css     sha384-l4UPAMHGzl7zwogLW4nOwaU2XTk6oiM1jhCRQstZEndoIiA2I5bg6fST3wzBSRBD
```

The font files are the exact relative targets from the pinned Icons CSS. Its cache query strings are retained. `manifest.json` records SHA-256 and byte length for all delivered assets, including licenses. Optional development source maps are not distributed. Update both Windows and Ubuntu copies together.
