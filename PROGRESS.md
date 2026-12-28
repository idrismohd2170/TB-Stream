# Progress (resume from the first unchecked box)

- [x] Desktop app (commit 1a0d8ce)
- [x] Audit fixes: cut-off stream marked watched, bad config wiped, subtitle matching,
      partial-load warning lost, expired items listed, broken API reply crash
- [x] Android app logic (JavaScript port of the library rules) with tests
- [ ] Android shell (Java WebView + mpv-android intent)
- [ ] Build signed APK (android/build.sh), check it, docs

Android plan: plain Java, no Gradle (Debian `android-sdk-platform-23 aapt apksigner zipalign
dalvik-exchange`). UI is the shared `index.html`. Playback goes to the mpv-android app
(`is.xyz.mpv`) using its intent extras `position`, `title`, `subs`. The signing key is never committed.
