# Nick Coston

Thirteen years inside localization and dubbing pipelines, five putting generative models into them.
I'm not a developer. I build these by directing a coding agent: I decide what gets made and how good it has to be.

[nccoston.com](https://nccoston.com) · [LinkedIn](https://www.linkedin.com/in/nccoston) · [All six, on one page](https://nccoston.github.io/nccoston/)

## Aroma

**[Watch both cuts](https://nick-coston.com/aroma.html)**

<img src="assets/aroma/poster.jpg" alt="Six scent pods on a bedside table under the Aroma logo" width="480">

A 35-second ad for a bedside alarm that wakes you with a smell instead of a sound, made for ElevenCreative's
The Search. The product doesn't exist: the jingle, the sound, the product and the picture were all generated. I made
the English and the Spanish at the same time, with the same hook and different smells, so neither one is a dub of
the other. It is a Chroma Awards nominee and got me invited to ElevenLabs' creative partner program.

## Brij and the Long Wave

**[Play it in the browser](https://nick-coston.com/brij/)** · [code](https://github.com/nccoston/brij)

<img src="assets/brij/workshop.png" alt="Brij in his radio repair shop on the Santa Monica pier, 1936" width="480">

A complete point-and-click adventure, written for the real SCUMM engine. It compiles to SCUMM v6 bytecode with
ScummC and runs in stock ScummVM, which is also how it plays in a browser tab. Brij runs a radio repair shop on the
Santa Monica pier in 1936. Both his parents are missing, and every night at ten past three his set picks up a signal
that shouldn't exist. Following it takes about an hour and goes from the pier to Merida, Sligo, Detroit, Singapore,
Jaipur and a sea cave in New Zealand, by one of three routes: with a friend, by wits or by fists. The art began as
paintings generated with Magnific, and the music and effects came from ElevenLabs. The look and structure honour
*Indiana Jones and the Fate of Atlantis*. The story, characters and art are original.

## Low Tide

**[Play it in the browser](https://nccoston.github.io/nccoston/lowtide/)** · [code](lowtide/index.html)

<img src="assets/lowtide/giant.png" alt="A long-necked giant rises from a chasm under a broken bridge and carries a lantern across to a figure in a red coat" width="480">

A short cinematic platformer in the style of Éric Chahi's *Another World*. A courier carries a lantern across a drained
sea floor and has to reach the lighthouse before the water comes back. The picture works under the old constraints:
flat polygons filled into a 320×200 screen, 16 colours a scene, 25 frames a second, no sprites and no image files.
The Polygons button shows the outlines. It is one HTML page with no libraries. The piano score came from Suno and the
creature calls from ElevenLabs; footsteps, wind and water are synthesised in the page. The look honours *Another
World*. The story, characters and art are original.

## The Victors

**[The board](https://the-victors-board.onrender.com/)** · [the write-up](https://the-victors-board.onrender.com/story) · [code](https://github.com/nccoston/nccoston/tree/claude/boards2go-migration-m2tgaf/victors-board)

A Michigan message board that had run continuously since 1995 lost its host and died. I rebuilt it in six days:
Python, SQLite, plain HTML, $7 a month. I kept the 1998 look the members wanted and kept building through the
season: photo uploads, polls, live scoreboards, an arcade, a Hall of Fame, a chat room with live voice that works
on phones, a members-only tier for the things that shouldn't leak, and an MCP server so any assistant can read the
board. Over 500 members use it, four months in. The write-up includes the incident log: the real production
failures and what I did about each one.

## Dub Room

**[Open the scene](https://nccoston.github.io/nccoston/dub.html)** · [code](dub.html) · [production notes](lastboat/)

One scene, carried into Spanish twice: once as a literal translation, once as an adapted dub. Both are measured
against the same picture for timing and lip closures. The picture's mouths follow the English performance, so when
a line runs long you see the voice keep going after the lips stop. Every line carries the director's note on why
it reads the way it does, including the ones where the literal translation already fit.

The scene is *The Last Boat*, and everything in it is generated: two voices designed for the parts, all eight
lines recorded in English and in both Spanish versions, a rain, dock and music stem that sits under every language,
and the picture. The sound is done. The picture is a working cut and not good enough yet. The
[production notes](lastboat/) say what was wrong with each round, what it cost, and what the Spanish measured once
real voices read it.

## Blue Room

**[How it works](https://nccoston.github.io/nccoston/showprep.html)** · [code](showprep/)

Blue Room is the weekly prep for a team podcast. An agent builds it the night after the game: a talk track, a deck
and a graphic for every card, written from a pack of sourced facts. I started it as the prep for Michigan Weekly,
which I co-host on Blue By Ninety, and I called it Show Prep until December 2026. The folder and the page address
still carry that name.

Season numbers and national ranks for both teams come from SportsDataverse and go into the fact pack with one
command. An eval checks that every number in an episode traces to a source, including when a fact is missing, two
sources disagree, or a fact tries to give the model orders.
