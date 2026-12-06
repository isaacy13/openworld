# FBI poster snapshot, read 2026-12-06T01:44:40Z

The FBI's public missing and wanted list (`list.json`, every item as api.fbi.gov returned it) and
1765 photos of the 862 open, named posters OpenWorld keeps (`photos.json`, `images/`), as
fbi.gov served them. OpenWorld's evaluation measures every curve on one of these snapshots, so
curves made on different devices or days compare the same posters (docs/decisions.md §24).

Written by `.github/workflows/poster-snapshot.yml`. Each snapshot is one new commit, and this
branch is never rewritten, so a curve names the commit it measured. The FBI's own page for each
poster is the authority. To ask for a photo to be removed, open an issue in this repository;
removing it from older commits means rewriting this branch, which the owner does on request.
