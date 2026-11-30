# OCDI / စွမ်းအားရှင်


Website: https://ocdi.digitalnetmyanmar.tech/


Public repository of the current website source and public news snapshot, 30 November 2026. No GitHub login is required to view or download.

- Source ZIP: https://github.com/pitshaw8-byte/OCDI/archive/refs/heads/main.zip
- Media downloads: https://github.com/pitshaw8-byte/OCDI/releases/tag/snapshot-2026-11-30
- Mobile project ZIP: https://github.com/pitshaw8-byte/OCDI/raw/refs/heads/main/OCDI-Mobile-Project.zip


- website/: Python application, JavaScript, styles, PWA and tests.
- sync/: PCT news, newspaper and push-worker source.
- data/ocdi-news-data.zip: catalog, search index, asset map and import metadata.
- data/ocdi-news-content.zip: complete individual news content files.
- Release snapshot-2026-11-30: all 38,281 public media files, 16,057,629,968 bytes, in 11 TAR archives.
- inventory.json and SHA256SUMS: scope and archive checksums.


## Restore


Download all 11 media TAR archives from the snapshot release into one directory. Run:


    python3 tools/restore_snapshot.py --media-dir /path/to/downloads --target ./runtime


The script copies source to runtime/releases/notification1, unpacks the news catalog/content there, and extracts media to runtime/assets. Use Python 3.13 to run server.py from runtime/releases/notification1 (port 8080). Configure HTTPS, a reverse proxy, origins and fresh private service data directories before deployment.


Current branding is စွမ်းအားရှင်. The approved signup minimum is 4 characters. Android APK/PWA artwork are included in the media library.


## Exclusions


Private user-account/password databases, sessions, private chats, push subscriber endpoints/private VAPID keys, SSH and signing keys, live credentials, caches and obsolete releases are excluded. Provision private credentials separately. Production files remain on the VPS. News published after the snapshot timestamp is outside this export. This snapshot does not create a recurring GitHub publication job.

