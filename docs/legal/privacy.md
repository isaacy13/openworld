# OpenWorld Privacy Policy

Effective: December 23, 2026

This policy covers the OpenWorld apps that OneX Engineering Limited Liability Company ("OneX Engineering", "OneX", "we") publishes for iPhone, Android, Mac, Linux, and Windows.

## In short

The app sends OneX nothing. OpenWorld has no account, no analytics, no ads, and no crash reports. Your files, the faces in them, and your results stay on your device. OneX never receives them. On Windows, a Microsoft component the app uses may send Microsoft information about its own use (section 4). Section 5 describes the poster photos and test data OneX handles outside the app.

## 1. What OneX collects

From the app, nothing. If you email us, we receive your address and message, and use them only to answer you and to keep any record the law or the Terms require. OpenWorld does not send OneX, or anyone else, your files, the faces in them, face templates, results, device identifiers, location, contacts, or usage data. OpenWorld does not use the camera or the microphone, and it does not run in the background. The one exception to "anyone else" is Microsoft's DirectML on Windows, described in section 4.

OneX does not sell or share personal information, and it does not use personal information for advertising.

## 2. What stays on your device

- **The file you choose** stays where it already was. OpenWorld only reads it and never deletes it.
- **A copy of a shared file**, made when the file has no place on disk, is kept in the app's cache. It is deleted when you choose the next file, when you delete its result, or at the next launch.
- **Video frames and pictures being read** are kept in memory only, and dropped after each frame. They are never saved.
- **The clip inside a motion photo** is copied, on Linux, on Windows, and by the command-line program on a Mac, to a temporary file while OpenWorld reads the file. Only your account can read that copy, and it is deleted when OpenWorld finishes reading it. If the program is stopped before then, the file can stay behind. The desktop app deletes files left behind for more than two days the next time it opens. The command-line program does not, so delete any file whose name starts with `openworld-motion-` from your temporary folder.
- **Face templates** (numbers that describe a face) are kept in memory only, and dropped when the scan has decided that face. They are never saved.
- **A result** (the faces found as small crops, each candidate's frame, and the report) is kept in the app's own data folder. It is deleted when you delete it, or the next time the app opens after 7 days or after its poster set expires, whichever is first.
- **The poster set** (FBI poster photos and their templates) is kept in the app's own data folder. It stops being used after 7 days and is replaced at each update. Deleting the app deletes it.
- **Settings** (the last model bundle and coverage you picked, and the version of these terms you accepted) are kept in the platform's app preferences until you delete the app.

Some of the faces in your files belong to other people. OpenWorld treats them the same way: on your device only, and deleted on the schedule above. See the Biometric Data Policy.

On iPhone, iPad, and Mac, results are excluded from iCloud and device backups, and on iPhone and iPad they are protected with the system's file protection. On Android, OpenWorld turns off app backup. On Linux and Windows, results are kept in your user data folder (`$XDG_DATA_HOME` or `%LOCALAPPDATA%`), protected by your account's file permissions. OpenWorld does not encrypt them itself.

## 3. When OpenWorld uses the internet

A scan never uses the internet. OpenWorld connects to the internet only when you ask it to:

- **Update posters** downloads the public FBI poster list and poster photos from `api.fbi.gov`, `www.fbi.gov`, and `fbi.gov`, over HTTPS. When fbi.gov refuses a photo, it downloads that photo from OpenWorld's saved copy of the FBI photos on GitHub (`raw.githubusercontent.com`), and only if the copy is at most 7 days old and the photo's hash matches. The requests name OpenWorld and carry no cookies. They send nothing about your files. These sites, including GitHub, see your device's internet address, as any website does.
- **Open FBI page** opens one poster's page on fbi.gov in your browser. Your browser, and the FBI's website, then work under their own privacy policies.

The policies and licenses are built into the app, so reading them uses no network. The FBI's handling of a visit to its sites is described in the FBI's own privacy policy, not this one.

## 4. App stores, your device, and Microsoft components

Apple, Google, and other stores collect data when you download or update an app, under their own policies. OneX does not receive that data beyond the aggregate download reports the stores give every developer. Your device's operating system may also keep its own records. OneX does not control either.

On Windows, OpenWorld runs its face models on your graphics card with DirectML, a Microsoft component that comes with the app under Microsoft's own license (listed under Licenses in the App). That license says DirectML "may collect information about you and your use of the software, and send that to Microsoft", that many but not all of these scenarios can be turned off, and points to Microsoft's privacy statement (https://aka.ms/privacy). Microsoft's statement, not this policy, governs that collection. OpenWorld cannot turn it off, and OneX does not receive it.

ONNX Runtime, the Microsoft library that runs the face models on Windows and Android, has its own usage reporting, which Microsoft's builds turn on by default. OpenWorld turns it off.

## 5. Poster photos and testing outside the app

**Saved poster copies.** OneX keeps public copies of the FBI's poster list and poster photos on GitHub, so the app can be tested and can show a photo when fbi.gov refuses it. A copy can be older than the FBI's own page, which is always the authority. To ask us to remove or correct a photo, email support@onexengineering.com.

**Accuracy tests.** OneX measures how often OpenWorld is wrong by using FBI poster photos and published sets of face photos made for research. The tests run on OneX's computers and on GitHub's. They make face templates, which are used only to measure accuracy and set the match cutoff, never to find or identify anyone, and never to train a face model. OneX deletes them within 30 days. No user's file is ever part of a test.

## 6. Children

OpenWorld is for adults. It does not knowingly receive data from anyone, including children, because the app sends OneX no data.

## 7. Your choices and rights

You can delete any result in the app, and deleting the app deletes all of its data. OneX receives no information about you from the app, so it has no files or results to look up, correct, or delete. If you emailed us, or you appear in a photo described in section 5, email us and we will answer your request.

California residents: OneX does not sell or share personal information, and the app does not send OneX any. Texas residents: OneX does not capture or receive biometric identifiers from the app; the app's face templates are made and kept only on your device (see the Biometric Data Policy). Washington residents: see the Consumer Health Data Privacy Policy.

## 8. Security

OpenWorld relies on your device's own security for what it keeps there. No method of storage or transmission is perfectly secure, and OneX cannot guarantee the security of your device, your operating system, or the FBI's websites.

## 9. Changes

If OpenWorld's data handling changes, this policy changes first, in the same release, and the new effective date is shown here. A change that sends any data off your device would be shown in the app, and you would be asked to accept it, before it takes effect.

## 10. Contact

OneX Engineering
15503 Vance Jackson Rd #4116, San Antonio, TX 78249, United States
Phone: 210-948-3009 · Email: support@onexengineering.com
