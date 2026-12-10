Status: research note, 10 Dec 2026; point-in-time, not maintained; tracked in issue #496; relates to D-117, D-228, D-306

# Using Dolby tools the person already owns (nothing shipped): what to look for on macOS

The idea: MeedyaMuxer ships no Dolby code. If the person already owns a Dolby-licensed tool, MeedyaMuxer could call it to make Dolby files (Dolby Digital, Dolby Digital Plus, Atmos, TrueHD, AC-4) or to turn a Dolby Atmos master into other files. This note is what was found on 10 Dec 2026 from public pages. Most Dolby pages could not be read from this machine, so every "not confirmed" below needs checking on a real Mac.

## What a tool needs for MeedyaMuxer to use it

1. Runs natively on Apple silicon macOS (not through emulation).
2. Has a command line or a scripting interface another program can call, with files in and files out.
3. Writes the format wanted (list in section 2).
4. Its licence allows another app to start it for the person (ask the vendor in writing; do not assume).

## 2. Candidates found

| Tool | Outputs (per Dolby/Apple pages) | Command line? | macOS status | Verdict for now |
|---|---|---|---|---|
| Dolby Atmos Renderer (standalone; replaces Production Suite / Mastering Suite) | Atmos master files; ADM BWF export; an MP4 with DD+ JOC for reference playback (an Apple Community user's claim) | None found in Dolby's pages (not confirmed either way) | Native Apple silicon: yes (Dolby's table) | Best source of Atmos masters; cannot be driven by another program as far as found |
| Dolby Media Encoder | Dolby Digital, DD+, DD+ with Atmos, AC-4, AC-4 IMS, TrueHD, TrueHD with Atmos (Dolby's page) | "File-based UI application": no command line mentioned | v3.5.0 lists macOS Catalina to Ventura; Apple silicon only through Rosetta; newer macOS not confirmed | Has the wanted outputs, but needs a person at the screen |
| Dolby Encoding Engine (DEE) | Dolby Vision, AC-4, DD+, DD+ Atmos, TrueHD, TrueHD Atmos | Yes: a command line and an API for third-party products (Dolby) | Reported (forum, not Dolby) as having no native macOS build | The only one built for being called by another program; macOS support unconfirmed; licensing is a business agreement with Dolby |
| Dolby Atmos Conversion Tool | Converts between Atmos master formats | Command line, Linux only (Dolby's page) | macOS GUI only for old systems | Not usable on macOS now |
| Apple Compressor | Dolby Digital and DD+ (E-AC-3) multichannel (Compressor 4.x guide) | Compressor has a command-line entry point in general (not confirmed for Dolby presets) | A user thread claims Dolby Digital was removed in Compressor 5.2 (unconfirmed) | Check the installed version first |
| Logic Pro | ADM BWF export (Atmos master), binaural stereo | None found | Native | A source of masters, not an encoder of Dolby files |
| DaVinci Resolve Studio | ADM BWF export from its own renderer | Scripting API exists in general | Native | DD+/TrueHD export not confirmed |
| Pro Tools, Nuendo | ADM BWF export | None found | Native | Same as Logic |
| macOS itself (`afconvert` / AudioToolbox) | Decodes AC-3/E-AC-3; **cannot encode AC-3** (tested on this Mac: encode fails with `fmt?`) | Yes | Native | No Dolby encoding from the system |

## 3. Things to check on your own Mac (cheap, no purchase)

- `afconvert -hf` lists what macOS can read and write; try `afconvert -f ac-3 -d ac-3 in.wav out.ac3` (this Mac: fails).
- Installed Compressor version and whether "Dolby Digital" is still in its format list.
- Whether your Dolby Atmos Renderer's File menu has any "export MP4 / DD+ JOC" or batch option, and whether Dolby's installer includes a command-line binary.
- Whether Dolby Media Encoder runs on your macOS version and whether Dolby supplies a command-line version to licensed customers.

## 4. Questions to ask Dolby (in writing)

- Is there a macOS command-line or API version of the Dolby Encoding Engine, and what licence lets a third-party app start a customer's own copy?
- May an app call a customer's licensed Dolby Media Encoder or Renderer on their behalf?
- Is there a licensed SDK for Dolby Digital Plus / TrueHD / AC-4 encode on macOS, and on what terms (MainConcept says registration with Dolby is required)?

## 5. Not planned, only hooks

Nothing here is built. If a scriptable tool is found, the route would be a person-chosen "use my own tool at this path" setting, off by default, with the result checked like any other companion file. Record any such decision as a new decision file.
