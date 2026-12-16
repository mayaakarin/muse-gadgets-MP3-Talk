# media.stream_file (rough public release)

A set of parts for putting Muse's replies out as voice + captions (or a full-screen page) on a Muse Gadget (ESP32).
Provisionally complete as of 2026-12-15; watching how it goes from here. This is not a polished public release, just the materials needed to reproduce it.

## What it does

## Returns voice (speech) for talk

Existing builds prepare a separate TTS, but this feature does not need one.
Muse covers all of it.
The previous build was made the same way, but this one is specialized for the talk feature.

At its core it is MP3 playback, with streaming and page-by-page display of the reply text added.  
It also works as plain playback: reading YouTube subtitle text aloud, playing audio itself as-is, and so on (ask Muse to make it with media.stream_file, and the gadget can play it).

Streaming was tested with playback of about 3 minutes.

### Command spec

Puts Muse's reply out as voice + captions (or a full-screen page) on a Muse Gadget (ESP32). It chases the MP3 while it is still being synthesized, so it starts sounding without waiting for the full text to finish synthesizing.

- One command: `media.stream_file {path, text?, kind?}`
- `path` required. Location of the MP3 file on the VM
- `text` optional. The full text to display. Plain text only, no markdown. Up to 2,000 bytes
- `kind` optional. `caption` is the caption band, `page` is the full-screen reader. Normally caption. No text means audio only
- Explicitly enable the switch `CONFIG_HOMEHUB_MP3_COMMAND=y` (default n)
- Required options when using the existing draw_file:
    - `CONFIG_MUSE_HATCH_COMPACT_BUFFERS=y`
    - `CONFIG_MUSE_STATIC_BUFFERS_IN_PSRAM=y`
    - Without them, internal memory is about 31.6 KB and draw_file (image sending) fails with failed to allocate. With them, internal memory is 54,263 B and images can be sent
    Required when using the existing draw_file

- `media_stream_file.patch` — ESP32 side. One consolidated patch against muse-gadget-sdk `8e5cc11` (2026-12-16), 11 files, +1669/-2
- `speak_stream.py` — VM side. Script that keeps writing the TTS output into an MP3 file that is being appended to

## How it works

When the VM receives the response text, it starts speech synthesis and continuously appends the generated audio to an MP3 file.
The ESP32 gadget receives the MP3 file path, response text, and display mode as command arguments. It reads the file in small chunks and starts playback without waiting for speech synthesis to complete.
The response text is displayed as captions.

This is not a socket pouring data out. The ESP32 chases, with Range requests, an MP3 file on the VM that is still being appended to: a file transfer in pieces.
From the playback side it looks like streaming; from the comms side it is polling. It is not HTTP chunked transfer either.

- VM side: `speak_stream.py` creates an empty MP3 file and appends and flushes the stdout of `tts speak --stream` (already MP3 as it comes out; no re-encoding) as it arrives. Beside it sits a status JSON (`<output>.json`: streaming / done / error, bytes written, final size)
- ESP32 side: repeats Range requests while advancing the offset, decodes from the frames that have arrived, and hands them to the audio task. Catching up does not mean the end; it waits a little and fetches again from the same position. The real end is judged from the completion state and final size in the JSON beside the file
- The text is not split anywhere. The full text goes to synthesis as-is (measured: first byte 565 ms for 10 characters, 546 ms for 149 characters; splitting does not make the first byte come sooner)
- What makes the start fast is starting in parallel. Right after creating the file and starting synthesis, issue the command to the gadget without waiting for the first byte. The ESP32 polls for the head and waits
- PSRAM is assumed. Nothing is accumulated as a whole, so memory does not grow with length
  <img src="TTS toMP3gadgetPlayback En.png" alt="Rough explanation diagram" width="480">


## Captions, page, and lip-sync

- Display and lip-sync come out only when there is `text`. Without it, sound only (the mouth does not move for sound effects or music)
- An own transparent full-screen layer is doubled over the standard UI, and the caption band and full-screen reader run on it. With captions it is transparent, so the avatar behind it shows through
- At the start, the own page is shown first, before fetching and decoding
- Captions page at 14 bytes per second. Even after the audio ends, they keep advancing at the same pace to the end of the text, then stop
- The page stays after playback ends. Closing is by tap or the next command. No return processing is in the code
- The own page is created on the first text and deleted when closed. Playback buffers are freed before the caption tail-advance
- For image + audio, send the image first and put no text on the MP3 side (text brings up a page)

## Prerequisites and applying

- Test unit: ESP32-S3, with PSRAM, verified on real hardware at 240x320 (FNK0104B). Screens under 200x200 fall back to the caption band even for `page`
- Standard CJK font (I needed it, so I enabled it)
- Base is muse-gadget-sdk `8e5cc11`. Confirmed the patch applies as-is (2026-12-16, `git apply --check` on a pristine tree)

```
git checkout 8e5cc11
git apply media_stream_file.patch
```

- Put these explicitly in the board's sdkconfig overlay (not built in by default):

```
CONFIG_HOMEHUB_MP3_COMMAND=y
CONFIG_MUSE_HATCH_COMPACT_BUFFERS=y
CONFIG_MUSE_STATIC_BUFFERS_IN_PSRAM=y
```

The last two are required. Without them, internal memory was about 31.6 KB and `display.draw_file` for a 240x320 image repeatedly failed with failed to allocate. With them, internal memory was 54,263 B and PSRAM 3,271,512 B, and the composite image + audio send went through.


## Using it on the VM side
In practice this is absorbed by an agreement with Muse, so the user does not need to be aware of it.

```
python3 speak_stream.py --text "こんにちは" --output ~/workspace/your_files/reply.mp3 --force
```

- `--voice` specifies the voice (default is default). `--language` defaults to ja. `--text-stdin` reads from standard input
- Starting in parallel is the key, so in practice launch the synthesis script in the background and immediately issue `media.stream_file` to the gadget. Issuing it after waiting for synthesis to complete makes it plain playback of a finished MP3
- To change the voice, tell Muse which voice to use and have it rewrite the code
- speak_stream.py was made for testing, so change it to taste

## Talk reply form (the agreement side)

- The existing talk reply returns just one character (a full-width space). This is not the reply body; it is the end flag for the existing talk
- The body (text + voice) is sent with `media.stream_file`. The body is not duplicated in the talk turn
- The flow is parallel. While the one character is returned and the existing talk enters its end judgement, the MP3 command starts captions and playback alongside

## Numbers (measured, 240x320 unit)

- Synthesis first byte: about 540–680 ms (does not depend on character count)
- Until playback starts: about 520–600 ms from the command (examples of 368 ms for a finished MP3 and 374 ms while appending)
- From Talk arrival to the start of audio transmission: as little as 2 seconds, depending on how long Muse takes to generate a reply.

## Verified / unverified

Verified:

- Playback of finished MP3s and MP3s being appended to (to the end)
- Full-screen page display, returning to the avatar by tap, lip-sync after closing the page
- Caption display, switching to a page during caption playback
- MP3 only, page text + MP3, caption text + MP3, talk captions, long talk captions, talk page type + voice
- Composite 240x320 image + audio send after adding the required options

Unverified / unidentified:

- Gaps at PCM chunk seams
- Small-screen fallback
- Button-stop wiring (not included; cancelling the existing talk does not stop MP3 playback)
- Strict display/audio synchronization (not included; captions run at an approximate pace)

## Notes

- The existing talk's `NOTE SENT - WAITING FOR MUSE` is fixed wording and can show through, overlapping, past the transparency of the own layer
- The Ready label stays up during captions (no code to erase it)
- When the upstream SDK moves, the patch is made to be re-planted onto a named base, not merged
