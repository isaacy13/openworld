# Where real poster photos could come from, 2026-12-04

Research note for the owner. Not a decision and not legal advice. The FBI list (`api.fbi.gov`) still answers; every poster photo is on `www.fbi.gov`, which still answered an honest non-browser client with the browser challenge (HTTP 403) on 2026-12-04. OpenWorld will not pose as a browser. The same day, the same honest client downloaded every kept poster's photo from a GitHub runner (143 posters, in two evaluation runs), so the challenge depends on the address asking, and the FBI remains the first source. Since 2026-12-05 a runner job can keep a daily copy of the lead photos for phones that are challenged ([decisions §15](decisions.md)); it is paused while real posters are off ([§18](decisions.md)). This note asks where else official photos could lawfully come from.

Checked from a datacenter address with an honest User-Agent. A home or phone network can answer differently. "Read" means the terms page was fetched and read during this research; quotes should be re-read before anyone relies on them.

## Findings

| Source | What it has | What its terms say about the photos | Answers a plain client |
| --- | --- | --- | --- |
| **Hong Kong Police missing persons** (data.gov.hk, `hk-hkpf-mp-missing-persons`) | 38 cases, each with a photo, as an XML feed | Read: the open-data terms allow download, distribution, and reproduction "for both commercial and non-commercial purposes", and name photographs as data. Attribution and an indemnity are required. | Yes: feed and photo both |
| **Wikimedia Commons**, FBI Ten Most Wanted category | About 440 files, each with its own licence tag | Read: the PD-USGov-FBI tag says the file is a work of an FBI employee and in the public domain in the United States. The tag is a volunteer's claim. | Yes, with rate limits |
| **Wikidata** | About 240 people with a photo and a date of disappearance | Per image, on Commons | Yes |
| **NamUs** (US Department of Justice) | The largest official US set of missing-person cases; count not verified here | Read through a summary: photographs "may be downloaded, reproduced and distributed without further permission" unless noted. Silent on automated access. No documented public API. | Not testable here |
| US Marshals, DEA, ATF, ICE, Secret Service | Most-wanted pages | Department of Justice sites are public domain "unless otherwise indicated"; some photos are marked as copyrighted | No: access denied to a plain client |
| California DOJ, Texas DPS missing persons | Photos on public pages | Terms not found or not read | Yes |
| UK National Crime Agency, EU Most Wanted, Australia's missing-persons site | Photos | Read: each one requires permission to reuse the photos | Not relevant |
| NCMEC, INTERPOL | Photos | Already ruled out in [legal-review.md](legal-review.md): their terms forbid this reuse | Not relevant |

No mirror of the FBI's photos on another official host was found.

## What this means

1. **Nothing replaces the FBI's own photos today.** The one source with explicit photo rights and a working feed is 38 cases in Hong Kong.
2. **The FBI's permission is still the real route.** [fbi-access-request.md](fbi-access-request.md) is written and ready to send.
3. **NamUs is the best second source, by request, not by scraping.** Its reuse policy is permissive and it is run by the Department of Justice, but there is no public API. Using its website's internal one is scraping. Ask the National Institute of Justice for a data export or sanctioned access, and say plainly that the use is face comparison. Many of its photos come from families, which is what "unless noted" is for.
4. **Commons can cover the FBI's best-known fugitives now**, joined to the live FBI list by name so that only open posters are kept and every card still opens that poster's fbi.gov page. Risks: the public-domain tags are volunteers' claims, some "FBI" files are really state or family photos, and many subjects are captured or dead, which the join with the live list removes. Counsel should see this before it ships.
5. **Hong Kong's feed could ship as a second, separately labeled source** if the owner wants a first real, licensed source end to end. It needs its own leaving line (Hong Kong Police, not the FBI) and a look at Hong Kong's personal-data law.

Every source beyond the FBI changes locked text: the app says "FBI posters" throughout, and [handoff.md](handoff.md) lists other sources as not v0. Adding one is the owner's decision.
