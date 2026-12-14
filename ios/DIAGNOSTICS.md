# iOS diagnostic log

The iOS wrapper writes a timestamped `Toontown-Diagnostics.txt` file into the app's Documents directory.

## Exporting a log

1. Install the diagnostic-enabled IPA.
2. Launch the app and wait until the connection/retry screen appears.
3. Leave it open for 10–15 seconds so startup and network failures are recorded.
4. Tap **Share diagnostic log** in the upper-left corner.
5. Save the text file to Files or attach it to the support conversation.

## What's recorded

- App launch and audio-session initialization.
- Each bundled local-file request, successful read, and missing-file error.
- WebKit navigation start, finish, policy decisions, and provisional-navigation errors.
- JavaScript console errors, uncaught exceptions, and unhandled promise rejections.
- Fetch and XMLHttpRequest start/result/failure events.
- WebSocket connect/open/error/close events.

Entries are timestamped. Common credential fields (password, token, authorization, cookie, session ID) and URL user-info passwords are redacted before writing. Do not manually add passwords, authentication tokens, or session cookies to the log.

The log is stored locally in the app's Documents directory and is only shared when the user taps the export button.
