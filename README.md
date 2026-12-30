# LocalAngel

Makes a family version of a film you own. You pick G, PG or PG-13, flip any filter you like, and press
Activate. What comes out is a new file beside the original in Plex, with the same length and the same
picture quality. The original is never touched, and nothing is cut.

It is a web page served by its own engine, made for a phone as much as for a computer.

> This is a personal project and it is still being built. It is not connected with Plex, or with the
> service its filter lists come from.

## What it does to a film

- **A swear word** is muted on every speaker, exactly where it is said. A clean word takes its place in the
  same character's voice; where that can't be done well, the room, traffic or music of the scene carries on
  underneath. The picture stays.
- **A scene** with nudity, sex or violence above your level becomes a black screen for its length. Text on
  it says what happens, in words that fit the level, so the story can still be followed.
- **The sound of a black screen** depends on the scene. Mild violence keeps its sound. A sex scene loses the
  people and keeps the music and the room. What the characters say there is spoken again in their own voices,
  reworded for the level, or shown as captions.

Still being built: a milder sound for very violent scenes, with the voices and the music kept and soft blows
and shots in place of the hard ones.

## Where the filters come from

People at a filtering service have marked thousands of films moment by moment. LocalAngel reads the list for
your title and lays it out as switches: language, sex and nudity, violence, and other things such as drugs. Each
heading opens down to its single moments.

Those marks are only good to about six seconds, and they belong to one cut of the film. So LocalAngel

1. checks that your file is the same cut, and refuses it if it isn't,
2. listens to the film, reads its subtitles, and finds the exact word behind each mark,
3. finds where the shots begin and end round each marked scene.

A title without a list is not processed. The lists themselves are not in this repository.

## How a film is made

- In most 4K films only the stretches that change are encoded again, and the rest is copied bit for bit. Films
  in older formats are encoded again from end to end. Dolby Vision, HDR10 and plain films all keep the kind of
  picture they had.
- The finished file is checked before it goes anywhere: the number of frames, the Dolby Vision data, the
  edges of every black screen, the silence of every mute. A file that fails a check is thrown away. There is
  no second-best version.
- The result is named as a Plex edition, for example `Drive (2011) {edition-Filtered PG}.mkv`, so Plex offers
  it next to the original.

## What you give up

- The new file has one English sound track, in 5.1 at most. A track that was changed can't stay Atmos.
- It has no commentary and no subtitle track, because those would bring the filtered words back.
- It filters what the list marks. What nobody marked stays in.
- A few files are refused, each with its reason, such as Dolby Vision profile 5.

## What it needs

- Linux with an NVIDIA graphics card, or a Mac with Apple silicon. It is developed on both, and films are made
  on the Linux machine.
- `ffmpeg` with libx265, `x265`, `dovi_tool`, `mkvtoolnix` and `whisper-cpp`
- Python 3.9 or newer for the engine, and a separate Python 3.13 environment for the models
  (`worker/requirements.txt`)
- A Plex server, and FTP access to the disk your films are on

No model comes with this repository. The scripts in `worker/lib/fetch_*.py` download each one from its maker
and check it. [ATTRIBUTION.md](ATTRIBUTION.md) lists them with their licences. One of them, the voice model,
is for non-commercial use only.

## Running it

```
cp config.example.json ~/.expurgate/config.json
chmod 600 ~/.expurgate/config.json      # it holds your NAS password and Plex token
python3 engine/preflight.py             # says what is missing
python3 engine/dashboard/server.py      # then open http://localhost:8766/
```

It knows no folder on your NAS until you pick them: Settings, "Library folders".

To reach it from your own phone, let [Tailscale](https://tailscale.com) carry it: `tailscale serve --bg 8766`.
The page then opens only for the Tailscale login the machine belongs to, and only on a computer, phone or
tablet: a machine that runs Linux is taken for a server and refused.

The code expects to live in `~/discretion`, from the project's first name.

`bash deploy/suites.sh` runs all the tests.

## Where things are

| | |
|---|---|
| `engine/` | the pipeline: lists, listening, planning, rendering, checks, and the server (`engine/dashboard/`) |
| `engine/web/` | the page |
| `worker/` | everything that runs a model, in its own process |
| `deploy/` | the tests, and sending the code to the machine that makes the films |
| `docs/` | how the filter lists are read, how new sound is recorded, measurements |

[CLAUDE.md](CLAUDE.md) is the working notebook: what was measured, what went wrong, and why things are the way
they are.

## Is this legal?

I am not a lawyer. In the United States the Family Movie Act (17 U.S.C. §110(11)) covers hiding parts of a
film *while it plays* in a private home. It says nothing about making a filtered copy, and that is what this
does. LocalAngel is a private tool for films you own, and nothing it makes is meant to be shared.

## Licence

None chosen yet. Until there is one, the code can be read here, and nobody has permission to reuse it.
