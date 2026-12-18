# MGoClean headlines

MGoBlog's latest posts as a Victors-board list: title, author, time and first line, each linking to the post on
mgoblog.com. It reads MGoBlog's public RSS feed (the one its pages advertise for feed readers) at most once every
ten minutes and copies nothing else.

Runs on Render as `mgoclean-headlines` (free plan, Python, root `mgoclean/headlines`, start `python app.py`).
Standard library only. To look at it locally on a saved feed:

    FEED_FILE=rss.xml PORT=8000 python app.py
