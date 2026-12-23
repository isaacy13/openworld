# OpenWorld Biometric Data Policy

Effective: December 23, 2026

OneX Engineering Limited Liability Company ("OneX Engineering", "OneX", "we") publishes OpenWorld. This policy describes the face data OpenWorld processes, where it is kept, and when it is destroyed. The app processes this data only on your device, and OneX never receives it. Section 7 covers the separate accuracy tests OneX runs. OneX publishes this policy so that anyone, including people whose faces are in a scanned file, can see exactly what happens.

## 1. What is processed

- **Face templates.** For each face that passes the quality checks, OpenWorld computes a template: a list of numbers that describes the face. It compares that template with the templates of FBI poster photos.
- **Face crops and frames.** A result keeps a small picture of each face found, and the frame of each possible candidate (at most 1,600 pixels across). These are photographs, not templates.
- **Poster templates.** OpenWorld computes a template for each FBI poster photo it downloads.

OpenWorld does not compute or keep fingerprints, voiceprints, iris scans, hand or body geometry, or any other biometric data. It reads no license plates.

## 2. Purpose

The only purpose is to show you, on your device, whether a face in a file you chose looks like the photo on a public FBI missing-person or wanted-person poster. OpenWorld never uses face data to train a model, to enroll anyone, to build a profile, or for advertising.

## 3. Where it is kept, and when it is destroyed

- **Templates of faces in your files** are kept in your device's memory only and never written to storage. Each is destroyed as soon as the scan has decided that face, and in any case when the scan ends.
- **Face crops and candidate frames** are kept in the result folder on your device. They are destroyed with the result: when you delete it, or the next time the app opens after 7 days or after its poster set expires, whichever is first.
- **Poster templates** are kept in the poster set on your device. The poster set stops being used after 7 days and is replaced at each update. Deleting the app deletes it.

The app checks the 7-day deadline every time it opens, so a result is never kept past the first launch after it expires. Deleting a result, or deleting the app, destroys it at once. Results are excluded from cloud and device backups on iPhone, iPad, Mac, and Android (Privacy Policy, section 2).

## 4. Disclosure

OneX does not receive, sell, lease, trade, disclose, or otherwise profit from biometric data, because OpenWorld never sends it off your device. OpenWorld has no account, no sync, no analytics, and no crash reports. On Windows, the face models run on your graphics card through Microsoft's DirectML, whose license lets it send Microsoft information about its own use (Privacy Policy, section 4); OneX receives none of it. Update posters downloads from FBI sites and sends nothing about your files (Privacy Policy, section 3).

## 5. People in your files

A file can show people other than you. OpenWorld cannot ask them for consent, which is why their faces are handled the same way as yours: on the device, never sent, and destroyed on the schedule above. The Terms of Use forbid sharing a result and forbid scanning files you do not have the right to use. You are responsible for any notice or consent the law where you live requires before you scan a file showing other people.

## 6. Security and incidents

Face data is protected by your device's own security: file protection on iPhone and iPad, app-private storage on Android, and your account's file permissions on computers. Because OneX holds no biometric data from the app, a breach of OneX could not expose yours. If a flaw in OpenWorld could expose face data on a device, OneX will fix it, publish a security notice on the project's GitHub page, and tell users in the next release.

## 7. OneX's accuracy tests

OneX makes face templates from FBI poster photos and from published sets of face photos made for research. Their only purpose is to measure how accurate OpenWorld is and to set its match cutoff. They are never used to identify anyone or to train a face model, and they are never sold or published. They are destroyed when the measurement is finished, and always within 30 days. No user's file is ever part of a test.

## 8. Contact

OneX Engineering
15503 Vance Jackson Rd #4116, San Antonio, TX 78249, United States
Phone: 210-948-3009 · Email: support@onexengineering.com
