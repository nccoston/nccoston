# The Last Boat

The real scene for [Dub Room](https://nccoston.github.io/nccoston/dub.html): generated picture, cast voices, and
one performance carried into Spanish twice. Dub Room plays it now.

**Where it stands:** the sound is done and the picture is a working cut. Both voices are cast, all eight lines are
recorded in English and in two Spanish versions, and the rain, dock and music sit under every language. The picture
on the page is the best of what has been generated so far, and it is not good enough: I rejected two rounds of
talking shots, and the reasons are below. It stays up until it is replaced. Everything was made on ElevenLabs by
directing a coding agent.

<img src="stills/wide.jpg" alt="A woman and a man facing each other on a rain-soaked dock at night, a fishing boat moored behind them" width="720">

## Listen

- [English](https://nccoston.github.io/nccoston/lastboat/mixes/en.mp3)
- [Spanish, literal](https://nccoston.github.io/nccoston/lastboat/mixes/es-literal.mp3)
- [Spanish, adapted](https://nccoston.github.io/nccoston/lastboat/mixes/es-adapted.mp3)
- [Rain, dock and music only](https://nccoston.github.io/nccoston/lastboat/mixes/me.mp3) (the M&E: the stem every language shares)

In the Spanish mixes each line starts on its English cue, and waits if the line before it is still speaking. That is
what a dub does when the text is too long, and you can hear the scene slip.

## The scene

A dock at night, in the rain. Mara sent Teo away. He came back.

| # | Who | English | Spanish, literal | Spanish, adapted |
|---|---|---|---|---|
| 1 | Mara | You came back. I told you not to. | Volviste. Te dije que no lo hicieras. | Has vuelto. Te pedí que no lo hicieras. |
| 2 | Teo | You told me a lot of things. | Me dijiste muchas cosas. | Tú me dijiste muchas cosas. |
| 3 | Mara | The boat leaves at midnight. Be on it, or be gone. | El barco sale a medianoche. Súbete a él, o desaparece. | El barco sale a medianoche. Sube, o márchate. |
| 4 | Teo | And if I don't? | ¿Y si no lo hago? | ¿Y si no lo hago? |
| 5 | Mara | Then I was wrong about you. Again. | Entonces me equivoqué contigo. Otra vez. | Entonces me equivoqué. Por ti. Otra vez. |
| 6 | Teo | Maybe. But you're still here. | Tal vez. Pero sigues aquí. | Puede. Pero sigues aquí. |
| 7 | Mara | Get in the boat, Teo. | Súbete al barco, Teo. | Métete en el barco, Teo. |
| 8 | Teo | Only if you come with me. | Solo si vienes conmigo. | Solo si vienes tú conmigo. |

## What's done

**Voices.** Both were designed for the parts, not picked from a library. Teo took three rounds: the library voices
were not masculine or sad enough, and the brief that worked was "very gravelly". Mara took four. The first designs
came back slow and slurred, the second too clean. The one that landed came from a femme-fatale brief and was chosen
by cutting each candidate line by line against Teo, not by listening to it alone.

**Lines.** Eight in English, eight literal Spanish, eight adapted Spanish, in the same two voices (Eleven v4). No
direction tags: a `[quietly]` tag turned Mara's first line into a whisper, and `[sad]` stretches a line by 10 to 25
percent. I have signed off the English reads. The Spanish reads are first takes and I have not been through them yet.

**Sound.** Rain, harbour water, a moored boat creaking and a distant bell (SFX v3), and a sparse music bed
(Music v2.5), mixed to one stem at about −27 LUFS. The finished mixes sit at about −19.

## What the Spanish measures

Length of the spoken line against the English, and how far behind the English the line ends once each line has had
to wait for the one before it.

| Line | Literal: length | Literal: ends late by | Adapted: length | Adapted: ends late by |
|---|---|---|---|---|
| 1 | 1.05× | 0.16 s | 1.10× | 0.31 s |
| 2 | 1.09× | 0.36 s | 1.10× | 0.52 s |
| 3 | 1.19× | 1.13 s | 1.03× | 0.66 s |
| 4 | 1.06× | 1.14 s | 1.06× | 0.66 s |
| 5 | 1.12× | 1.46 s | 1.26× | 1.47 s |
| 6 | 1.04× | 1.34 s | 0.86× | 0.94 s |
| 7 | 1.19× | 1.51 s | 1.07× | 0.90 s |
| 8 | 1.12× | 1.63 s | 1.32× | 1.34 s |

The literal version never recovers: every line is longer than the English, and by the last line it is 1.6 seconds
behind. The adapted version wins back time on lines 3 and 6 and finishes closer. But it is not good enough yet.
Adapted lines 1, 5 and 8 came out longer than the literal ones they were meant to beat. The syllable count said
they would fit, and the voices said otherwise. Those three need rewriting before this goes on the page.

## The picture: two rounds, neither good enough

<img src="stills/mara.jpg" alt="Mara in close-up, looking straight into the lens" width="355"> <img src="stills/teo.jpg" alt="Teo in close-up, looking straight into the lens" width="355">

| Round | How it was made | What was wrong |
|---|---|---|
| First cut | Each close-up still plus its line, through Creatify Aurora | Static. The lips moved and nothing else did. Teo's lip sync was worse than Mara's. |
| Test A | Aurora again, with a prompt asking for acting | A little more head movement. Same problem. |
| Test B | LTX, picture generated from the voice | The most alive, but the face went soft and drifted off-model inside three seconds. |
| Test C, then all of Teo | Runway Gen-4 Turbo for a silent acting shot, then Sync 3 for the lips | The cleanest lips. But the head nods. It is movement for its own sake, not a performance. |
| Mara, line 1, in A and C | As above | Her lips still read "mot to" on "not to", and never form the "you" in "you came back". |

What I take from it:

- **The stillness and the nodding were both directed.** The first prompt told the model to hold still. The fix
  listed movements, so the model moved. Neither prompt said what the character wants.
- **An acting shot made silent cannot react to the words.** The body is generated first and the lips are fitted
  afterwards, so nothing in the performance is caused by the line.
- **The lip faults follow the voice take.** Two different lip models made the same mistakes from the same recording.
  The take sounds right and reads wrong.
- **The blocking was wrong before any clip was made.** Both close-ups are centred and play straight into the lens.
  Nobody looks at anybody. There is no over-the-shoulder and no two-shot apart from the wide.
- **Measuring did not stand in for watching.** A head-movement measure agreed with "static" and could not tell
  acting from nodding. A lip-sync score ranked Teo above Mara, the opposite of what was on screen.

## What it cost

About 62,000 ElevenLabs credits so far. Roughly two thirds of that went on picture.

| Step | Model | Credits |
|---|---|---|
| Still | GPT Image 2.5 | 190, or 433 with a reference image |
| Voice design | ElevenLabs voice design | 100 for three previews |
| Line | Eleven v4 | 25 to 50 a take |
| Talking clip from a still and a voice | Creatify Aurora | about 848 a second, billed in whole seconds |
| Silent acting shot from a still | Runway Gen-4 Turbo | about 303 a second |
| Lip sync onto a shot | Sync 3 | about 775 a second of speech |
| Picture from the voice | LTX audio-to-video | about 650 for a 2.5 second line |
| Sound effect | SFX v3 | 33 to 50 |
| Music, 40 seconds | Music v2.5 | 600 |

## What a restart needs

1. A shot list before any generating: eyelines, a two-shot, over-the-shoulder singles, who looks where on each line.
2. New stills to that list, with the actors looking at each other.
3. One line taken all the way through before making eight. Line 1, because it carries the lip problem.
4. A new take of line 1, checked on the lips and not only by ear.
5. Direction that says what the character wants, not which way the head goes.
6. Shots longer than their lines, so the cut has air.
7. Then the Spanish rewrite and new measurements.

## Files

| Path | What it is |
|---|---|
| `audio/en`, `audio/es-literal`, `audio/es-adapted` | The line recordings, `L1.mp3` to `L8.mp3` |
| `stems/` | Rain, water, two creaks, two bells, music, as generated |
| `mixes/` | The four mixes linked above, and `timings.json` with every line's measured start, end and overrun |
| `picture.mp4` | The working cut on the page: Mara from the first cut, Teo from the Runway and Sync 3 round, the Runway wide |
| `scene.json` | The manifest Dub Room loads: the lines, the director's notes, the shots, and where the sound and timings are |
| `stills/` | The wide and the two close-ups the shots were made from |
| `mix.py` | Builds the mixes and the timings from the recordings and stems: `python3 lastboat/mix.py` (needs ffmpeg) |
| `IDS.md` | The ElevenLabs flow, voice and generation IDs, for picking the work back up |

To replace the picture, cut new shots to the same timeline, save them over `picture.mp4`, and update the shot
times in `scene.json` if the cuts move. The source clips and the rejected tests are on the ElevenLabs flow, by the
IDs in `IDS.md`.
