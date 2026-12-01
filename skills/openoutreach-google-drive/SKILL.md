---
name: openoutreach-google-drive
description: Find, read, download, upload, or organize Google Drive files for OpenOutreach using the repo's Google authentication (gauth). Use for Drive links, folders, PDFs and campaign assets in this project; never use Codex-connected Google Drive accounts as a fallback.
---

# Google Drive through OpenOutreach

Use OpenOutreach's own Google authentication and the Drive API for this
project's Drive work. The user's standing preference includes discovery and
verification: do not use Codex Google Drive connectors, MCP account discovery,
or plugin file searches, even when they are available. Do not ask the user to
choose between those connected accounts. A later explicit request to use a
different route can override this preference for that task.

## Resolve the repo identity

- Work from the OpenOutreach repository root with `.venv/bin/python`.
- Inspect current Drive/auth helpers and `linkedin/conf.py` before use. Reuse
  their configured credential paths and refresh behavior. Never embed tokens,
  client secrets, private keys or credential contents in the skill or logs.
- The existing attachment reader is
  `email_assets/providers/google_drive.py:GoogleDriveSource`. It uses the
  service account configured by `GOOGLE_SHEETS_CREDENTIALS_PATH` with
  `drive.readonly`. Despite the setting's name, this is also the attachment
  reader's Drive identity. Paths are machine-specific; use the configuration,
  not a copied absolute credential path.
- This service account can read files shared with it; it is not Arian's or
  Eddy's personal My Drive. `service_account_email()` identifies the reader
  and `access_hint()` gives the correct sharing address without exposing a key.
  Gmail aliases and Calendar tokens do not establish Drive access.
- For account-specific operations or uploads, use a repo-managed Drive OAuth
  client/token if the current checkout provides one. Resolve the intended
  Boundera account from the task and existing mapping; verify the Drive
  identity and granted access before writing. Do not assume a token has Drive
  scope because the OAuth app lists that scope in Cloud Console.
- If the necessary repo token, helper, scope or file permission is unavailable,
  report the precise blocker. Do not fall back to a connector account, switch
  Google identities, or broaden scopes to get around it. Continue auth setup
  when the user has already authorized that setup; ordinary token refresh
  needs no new confirmation.

## Use the API

For the current read-only integration, reuse the provider directly:

```python
from email_assets.providers.google_drive import GoogleDriveSource

source = GoogleDriveSource()
drive = source._drive()  # Existing repo-authenticated Drive v3 service.
```

Use `source.parse_link`, `source.metadata`, and `source.download` for supported
binary files. For general Drive searches, folders or native Workspace file
metadata, use the same authenticated `drive` service; the attachment wrapper
deliberately rejects folders and native Docs/Sheets/Slides. Follow
`../openoutreach-google-sheets/SKILL.md` for Sheet contents and edits.

- Resolve a supplied URL/ID directly. For a name, search only the relevant
  folder/type/name, exclude trashed items, request the fields needed, and
  follow pagination. An empty result means this identity found no accessible
  match, not that the file does not exist in another account.
- Confirm the file/folder ID, name and parent before acting; names are not
  unique. Keep the configured reader separate from the file owner and target
  folder. Do not create replacement folders merely because access failed.
- Read/find requests stay read-only. For an authorized upload or organization
  change, use the repo's write-capable Drive identity and the exact intended
  parent. Check for an existing result before creating another, then verify
  returned IDs, metadata and content/hash where relevant through the API.
- Preserve existing privacy. Apply sharing changes only within the user's
  authorized scope; never make campaign assets public to avoid an access
  problem. On an uncertain upload, reconcile by reading before retrying.
- Keep routine work in the API. An already-open browser does not select UI
  automation; open it only for a requested UI action or authorized interactive
  auth step.

## Campaign PDFs and email assets

Follow `docs/email-attachments.md` for reusable campaign attachments. A Drive
upload alone does not register, approve or assign an `EmailAsset`, change a
message program, activate a campaign or authorize sending. Perform those steps
only when included in the user's instructions. The sending machines' existing
service-account reader must be able to download the private file, and the
downloaded bytes must match the reviewed SHA-256. Use
`../boundera-personalized-collateral/SKILL.md` for PDF production and
`../gmail-oauth/SKILL.md` for an explicitly requested one-off email.
