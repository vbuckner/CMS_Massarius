restrictions
- do not use libraries (python orotherwise) where you dont need them
- my_sql - local server only
- outlook via logged in and python library (we have no choice)
- do not read emails etc to claude cloud, only remain local
- anything llm is installed with qwen - try to use this to analyse the emails
- simple python web page for interaction
- if a step is done, add a tick after the '-'
- update the version number small amounts unless instructed otherwise
- ✓ hold an info md for claude (you) to read and remember
- ✓ hold a change log per version - summary of change(s)

- Info for user
  - cd C:\Dev\GIT\CMS_Massarius\v1
    python server.py
    (page: http://127.0.0.1:8780 - in a NORMAL cmd, not 'Run as administrator': from an admin cmd the scans cannot
    reach Outlook)
  - net start MySQL80

  - the old version, only if you want it
    - cd /d C:\Dev\GIT\CMS_Massarius\v0
      python server.py
      (page: http://127.0.0.1:8770)

version: v 1.0.18

How this file is laid out: newest requests first, then what is still open (grouped by subject), then the goals,
then what was done earlier (older at the bottom).

==================================================================================================================
1. NEWEST REQUESTS (newest first)
==================================================================================================================

v 1.0.18

- ✓ ask > status >> anything llm seems to not be responding now. timing out. Can you check what the problem is? it mentions an api key...
  - answer: the key is fine (the app's own check reached AnythingLLM and read the workspace). The timeout is the model:
    AnythingLLM's model is now Qwen3.5-4B (Settings > LLM), a model that thinks for 1,000+ words before answering, on the
    engine's default load (part on the processor, 3-9 words/s): minutes per answer, longer than the app waits (5 min), and
    requests queue behind each other (one at a time). The '/no_think' in our prompt is a Qwen3 switch; Qwen3.5 ignores it.
    Earlier scans (17 Dec) answered in seconds each.
  - ✓ the message said 'check its API key' for any failure: now it says refused key (401/403), too slow, or not running.
  - ✓ fix (you chose 'ask the engine directly'): the to-do, status and problems questions now go straight to AnythingLLM's
    model engine, like translating: Qwen3.5-4B (else Gemma 4B, else Qwen 8B) with thinking off, every layer on the graphics
    card, a window of 12,288 words for whole conversations. Made-up emails: a to-do question 1-8 s (was 5 minutes and a
    timeout), a 4,600-word conversation 2 s. Translating and these questions can run at the same time: the engine holds one
    model, so a question waits until the answers on their way are done, then the model is swapped (a status question
    during a translation took 23 s in a test, all of it answered). The AnythingLLM key is no longer needed while the engine
    answers; if the engine is off, the AnythingLLM workspace is asked as before. AnythingLLM's own chat is unchanged.

v 1.0.17


- ✓ ask
  - ✓ teams azure tickets
    - ✓ filters shoulw be to the right of the assign / none of these buttons (spaced with a button width)
    - ✓ filters doesnt seem to apply to the teams list (those with names are still showing - unless that is not what is meant to happen ?)
      - answer: they do apply (tested: with both unticked only the emails waiting for you show; ticking 'Show assigned'
        adds the ones that already have a company, 'Show ignored' the ones you said 'None of them' to). What still shows
        in the Names column are the '+ Company' buttons: those are not assigned, they are suggestions (the email
        names that company in its subject or text, but it names two, or you have not picked yet). Click one to
        assign it. If you meant those too should be hidden, say so: I can add a third tick for them.
  - ✓ not on list
    - ✓ emails with attachments of jpg and png
      - ✓ possible to show them in a div, inside the email div, dropdown of the attachments, once selected displays underneath the selector
      - note: 'Show images' still switches it on / off. The dropdown lists the pictures by file name; none is shown until
        you pick one. Click the picture for full size.
- ✓ to-do
  - ✓ look for to-dos button
    - ✓ style like the menu items, gradient, but light blue
- ✓ check all buttons that have a colour are using the similar style to the menu buttons, ie with a gradient and an edge. however what ever colour they aren the gradient should reflect that. possibly hold a few set gradients in the css?
  - note: five colour sets are held at the top of style.css (purple = the menu, blue, light blue, light green, red; dark mode
    has its own shades in dark.css). A button takes one with `btn3d btn-<colour>`. Now using them: Scan now (blue),
    Re-check the mapping and Apply (light green), Translate to English (purple), Look for to-dos (light blue), every
    'primary' button (Assign, Apply tag to them, Find problems: blue), every Stop (red) and the finance money button
    (green). Plain buttons (Save, Remove, Done, Clear...) stay as they were: say if any of those should get a colour.

v 1.0.16

- ✓ ssps and clients
  - ✓ when saving an update, replace the save button with a spinning icon, revert back once saved
- ✓ ask
  - ✓ not on list
    - ✓ ignore emails including 'sent a message' in the subject and from teams
      - note: Teams 'x sent a message' notifications are no longer offered there. Other Teams / Azure emails still are
        when an address on them is unknown: say if those should go too.
    - ✓ always show the assigning - 0 selected area
      - note: Apply is greyed out until something is ticked.
    - ✓ style the apply button to be like the menu ones, but in light green (with the gradient)
    - ✓ add an checkbox option (one button space from apply) which you can show/hide images in the emails - default show
      - ✓ on the email display, if the attachment is a png or jpg, can we see them on the email - show if the option is selected
      - note: 'Show images' next to Apply. It covers every opened email (kept in the browser). The pictures are the ones
        the scan saved (screenshot-sized, not signature logos); click one for full size. They are served by id only,
        checked to be a real PNG / JPEG under the attachments folder, and never run.
- ✓ check that the translation via anything llm is utilising the translation model instead of the normal one. perhaps grab some email text and time as a test? Let me know the results (atm estimated time to process all 600+ emails is 12 hours and climbing)
  - answer: it was already using the small translation model, not AnythingLLM's normal one: 60 of the 69 translations
    done so far are by Qwen3.5-4B (the 4 by the Qwen3 8B were before the switch; 5 are older, model not recorded). No
    Gemma or other translation-only model is downloaded, so Qwen3.5-4B is the first of the list that is there.
  - answer: the slowness was how it was loaded. The engine's default leaves 1 GB of the 4 GB card free and runs the rest of
    the model on the processor: 9 tokens/s. With every layer on the card (`-ngl 99`) it is 36-38 tokens/s; with two emails
    at a time about 56 tokens/s in all. Timed on made-up Dutch (1,274 characters): 28.5 s as it was, 7.0 s all layers on
    the card, 9.0 s for two at once (4.5 s each). 8 made-up emails: 20 s one at a time, 10 s two at a time.
  - answer: 601 emails wait (596,000 characters, about 990 each). At the old speed that is 5 hours or more of pure
    writing; now about an hour (page estimate starts at 6 s each, then follows the real speed). Built: the engine is loaded
    with `-ngl 99` and `--parallel 2` (settings `lemonadeArgs`, `translateParallel`; 3 at once fits too but leaves almost
    no graphics memory). If the card is too full for that it falls back to the engine's own choice. Not possible: the
    engine does not allow switching off the picture (vision) part of the model.
  - ✓ is there a free option with google translate? worth checking?
    - answer: the official Google Cloud Translation API gives the first 500,000 characters a month free, then $20 per
      million: this backlog would be about $2 over the free part. There are free unofficial web routes too (no key, but
      rate limited and against their terms). Both send every email's text to Google, which is against 'only remain local',
      so it is NOT built (the code refuses an engine that is not on this PC).
    - tried (you said yes): the Gemma 4B. There was no Gemma on this PC (AnythingLLM's list, its storage folder, Ollama and
      LM Studio were checked), so Gemma-3-4b-it (3.3 GB, Hugging Face via AnythingLLM's own engine, 1 minute) was
      downloaded. The engine offers no translation-only model (no TranslateGemma, no Opus-MT) and Opus-MT would need extra
      libraries, so that was not tried. Same prompt, same settings, made-up Dutch / German / French, 12 texts two at a
      time after warm-up: Gemma 2.0 s each (325 characters/s), Qwen3.5-4B 2.5 s each (271): Gemma about 20% faster. 8 made-up
      emails through the real pipeline: Gemma 8-9 s, Qwen 10 s. Quality is about level (Qwen wrote 'Dear Vera' where Gemma
      wrote 'Best Vera' for 'Beste Vera'; Gemma wrote 'accounting' where Qwen wrote 'administration'); neither added or
      dropped content. It is first in your order, so it is now what translates, with no code change. After the model is
      loaded fresh, the first minute is slower (it was 40 s for 8 emails once). For the 601 waiting emails: about 35 minutes.

v 1.0.15

- ✓ ask
  - ✓ teams azure section
    - ✓ always show the selected, pick company etc
    - ✓ add a toggle/filter checkbox for the already have names assigned
      - note: 'Show assigned (n)', off by default.
    - ✓ add an option to show ignored (checkbox filter) or hide (default)
    - ✓ if the none of them is selected, remove all assigned names, mark as ignored.
      - note: a company that was there by an address on the email is taken off too.
    - ✓ if a company is selected, add it to the names, mark as not ignored
      - note: an email can now have several. To swap a wrong one: 'None of them', then pick the right one (or 'Not
        theirs' on the company's page).

v 1.0.14

- ✓ title and menu bar
  - ✓ can we keep that at the top of the page, scroll the lower part
  - ✓ may be a hovering pop up arrow to the top, in the bottom right corner
    - ✓ when clicked, returns the page to the top
    - note: the arrow appears once the page is scrolled a little. Picking a tab also starts it at its top.
- ✓ ssps and clients
  - ✓ mapped
    - ✓ lets make it a div, scrollable, max height 600px and collapsable
  - ✓ domains not listed / not mapped
    - ✓ div, scrollable, 600px max height
    - note: under the cog. The column names stay in view inside each box. 'Mapped' starts open. The domains box still
      holds the busiest 50 (the filter finds the others).

v 1.0.13

- ✓ Teams and Azure emails about clients or SSPs: assign them properly (asked in chat)
  - note: they come from Microsoft / Zendesk, so the address says nothing. One that names exactly one company (its
    name, its domain's name or one of its sites, in the subject, else in the text; links do not count) is put on that
    company's list, shown as 'named: ...'. The others wait on Ask under 'Teams / Azure / ticket emails to assign':
    click a name, or tick and Assign, or 'None of them'. 'Not theirs' takes a wrong one off again.
  - note: a Microsoft or zendesk.com domain can no longer be added to a company (a person there by full address can).
  - note: redone after a scan, after your list changes, on 'Re-check the mapping' and when the server starts.

v 1.0.12

- ✓ ask
  - ✓ when I search
    - ✓ initially use the filtered/labeled emails
    - ✓ secondly search emails (from, to, cc), subject for the text entered
    - ✓ adjust the latest 20 to be the latest 20 using the filter
    - note: typing shows first the companies on your list that match (and their emails, as before), then 'Emails with
      ... in From, To, Cc or Subject': every held email with that text (the latest 50, with the total), without the ones
      of the company already shown and without reports, each with its company and mailbox labels. 'Not on your list'
      now holds the latest 20 that have the text.
- ✓ scan
  - ✓ next to days back, show max days
    - note: 'up to 365 · already stored: the last N days'. 365 is how far back a scan can be asked to go.
  - ✓ add a button to run the english conversions
    - ✓ shouldnt interrupt the page usage
    - ✓ run in background
    - ✓ spinner like the others whilst running
    - ✓ show the number of emails left to be converted and approx time.....
    - note: 'Translate to English' on the Scan tab does every held email that is not English and not yet translated
      (not reports, not ignored domains), newest first, with a Stop. It runs in the server: you can use the page, but
      closing the server ends it (press it again to carry on - done ones are kept). The time starts as a guess of 8
      seconds each, then follows the real speed. Running to-dos or problems at the same time slows both (two models).

v 1.0.11

- ✓ ask
  - ✓ the emails. can they have a coloured label for me (green), finance (purple) and billing (orange) stating the email location (if it is in more than one place list one above the other) using a font that is 60% normal
    - note: in the Mailbox column of every email list (also 'Not on your list' and 'Taken off this list') and on the
      email a to-do came from: 'me', 'finance', 'billing', one above the other in that order, at 60% of the normal
      size. Point at one for the full mailbox name.
    - note: also fixed - the orange / purple of 1.0.9 had spread to other small labels (site live / ended, to-do
      chips); it is now only on 'from them' / 'to them'.

v 1.0.10

- ✓ add the translate after scans - attempt to use gemma 4b, if not in, then qwen 4b, if not in qwen 8b.
  - note: built. After the to-dos, a scan translates the new emails of its 'days back' that are not English (not
    reports, not ignored domains). The model is picked from what AnythingLLM has downloaded, in that order; you have no
    Gemma, so Qwen3.5 4B is used. On made-up Dutch: 3 to 12 seconds an email, against 10 to 21 with the 8B before,
    plus about 10 seconds once to load it. Opening an email that has no translation uses the same model.
  - note: the scan asks AnythingLLM's model engine itself (on this PC, 127.0.0.1) so it can choose the model and
    switch 'thinking' off; if the engine does not answer it uses the AnythingLLM workspace as before. To-dos,
    problems and status stay on the workspace's model (8B), so the two swap in and out.
  - note: TranslateGemma (the Gemma made for translating) wants its own kind of request and is untested; if it fails
    the next model in the order is used.
- ✓ add to the info pop up (if there isnt one, add one) by the scans area; mention that the other models could be downloaded and installed to the LLM.
  - note: a blue i next to the buttons on the Scan tab: what a scan does, which model translates right now, and that
    other models can be downloaded and installed in AnythingLLM.
- ✓ Add these updates to the steps

v 1.0.9

- ✓ ask
  - ✓ from them (label) change background colour to light orange; gradient lighter to lght to lighter orange
  - ✓ to them (label) change background colour to light purple; gradient lighter to lght to lighter purple
    - note: in every email list; 'copied to them' is purple too.
  - ✓ option to list the last 20 emails, not classed as client, ssp, other, nor report.
    - ✓ select via tick
    - ✓ apply client/ssp/other/report
    - note: on the Ask tab, the folded line 'Not on your list: the last 20 emails'. Tick, choose client / ssp / other /
      report, Apply. Client / ssp / other add the address shown under 'Will add' to a company (the sender's domain, or
      for your own emails the outside recipient's; the whole address for gmail and the like), so ALL emails of that
      address then show under it. Type a company name (an existing one keeps its own type), or leave it empty for one
      new company per address, named after it - rename under the cog. Report marks that subject from that sender,
      later ones too; a reply or forward cannot be a report. Emails with nobody outside Massarius, and domains you set
      to 'Ignore', are not listed. A wrong one: remove the domain under the cog.

v 1.0.8

- ✓ need another button to re-evaluate the mapping of the emails
  - ✓ set to the right of scan
  - ✓ colour gradient similare to the top buttons, but in a light green
  - note: 'Re-check the mapping' on the Scan tab. It works out again, from the emails already held, which company
    each one belongs to (nothing is read from Outlook, nothing is stored per email - the lists follow your domains at
    once anyway, so this is for seeing it). It says how many emails are on a company's list, on more than one, and on
    none, and what changed per company since the last time you pressed it (the first press only keeps the starting
    point). It also refreshes the lists and counts on the page.
- ✓ scan button
  - ✓ colour gradient in a darker blue

v 1.0.7

- scan
  - ✓ confirm that the ssps/clients and others are being mapped via a tag; or some other route?
    - answer: not via a tag. Each SSP / client is a company on your list (cog > SSPs & clients) with domains and
      addresses. An email belongs to it when an address on it (from, to or cc) is at one of those domains (subdomains
      included) or is one of those addresses. Nothing is stored per email: it is worked out each time the page asks.
      Tags are a separate thing, put on by hand only (11 on emails so far); v0's rule-based tagging was not brought over.
  - I changed wppmedia to wpp
    - ✓ i need a way to re-evaluate the emails to tags -> no need to re-pull, just reassign?
      - answer: neither is needed. Change a domain on the list and the lists and counts follow at once, from the emails
        already held. Nothing is re-pulled, and there is no stored tag to redo.
    - ✓ also there were emails about the aa that had nothing to do with wpp media.
      - ✓ check whether it was in a previous email and pulled from that? or whether there is something wrong with the automapping
        - answer: not pulled from a previous email: an email is matched only by its own addresses, never by its
          conversation or an earlier email. Counts now (no text read): WPP / TMP has 1 domain and 12 emails, and none of
          them carries another outside company's address. 65 emails have an address with 'wpp' in its domain, at 2
          domains: 12 are on WPP / TMP and 52 are on no list (the other domain, probably the one you had before).
          The automapping cannot know what an email is about: when an agency's person writes about AA, it lands with
          the agency. I cannot say more without reading them.
          Built (1.0.7): each email in a company's list says 'via from: address' (which address, from / to / cc, put it
          there), and a small 'Not theirs' button takes it off that company's list. The email stays held; the fold
          'Taken off this list' under the emails shows them, with 'Put back'. It also leaves the company's counts,
          problems and to-do lines. Nothing is done automatically: it is your call per email.
  - ✓ confirm whether it is possible to auto translate the body text to english (present this first) and collaspe the original lang body (incase need to see the normal)
    - answer: yes.
    - note: built (1.0.7). Open an email that is not in English (on Ask, Reports or To-do): the English comes first,
      translated by AnythingLLM on this PC (about 15 to 25 seconds for a typical email), and the original is folded under
      it. The translation is kept in MySQL (new table), so each email is done once. Only the email's own text is
      translated, not the earlier messages quoted under it, and a long one is cut at 3,000 characters. English is
      skipped by word lists; an email too short to tell has a 'Translate to English' button.
    - ✓ can anything llm be used to translate?
      - answer: yes. Tried on made-up Dutch and German: good English. About 12 seconds for a short email, over a minute
        for a long one. It does not reliably answer 'already English', so the page would skip English by word lists.
        About 640 of the 2,345 held emails look non-English (about 610 Dutch, 27 French; rough count).

v 1.0.6

- idea for summary ssp
  - current status
    - live/used (ad tech have a section for this - tbd how to read)
      - note: not built - waiting for you: how that section is read.
    - revenue for last week and last two months (via BQ later)
      - note: not built - waits for BigQuery (section 2, E).
    - ✓ problems (list of (possible) problems that the latest emails are trying to sort)
      - note: built. Open a company on the Ask tab > 'Problems' > 'Find problems in the emails'. AnythingLLM
        (on this PC) reads each conversation of the last 60 days (about 13 seconds each) and lists what is
        wrong, open or closed. Change the words or open / closed, or 'Not a problem'; what you change is not
        overwritten. A conversation is read again only when a newer email arrives. Not automatic after a scan.
    - last invoices received (go back 35 days) (via records held / my_sql db)
      - note: not built - MySQL holds no invoice records yet. Say where they will be (your other chat?).
- ideas for summary client/publisher
  - current status
    - ✓ list of sites, whether they are live - my_sql 'site to subpub' table
      - note: built, for clients. The 'Sites' box reads central_db (read only): publisher > sub publisher > site,
        live / ended / not started by the start and end dates. 5 of your 22 clients have the same name as a
        publisher there: pick the publisher for the others under the cog (SSPs & clients).
  - ✓ problems / questions
    - ✓ attempt count of problems in the last 60 days via my_sql records
      - note: at the top of the Problems box: open, closed, and how many had an email in the last 60 days.
    - ✓ list of the latest emails problems -- summary from all emails
      - example - i've note been paid sent 10th dec -- response from massarius 11th dec payment made (probably closed)
      - example - stats on dashboard are missing - (open) no response yet

v 1.0.5

- ✓ ask
  - ✓ when suggesting via llm -> once clicked show a spining shape, random each time its ran, spinning in a colourful circle, mild pulsing
    - note: next to 'Suggest from the latest emails'. Small shapes (circles, boxes, diamonds or triangles, never the
      same twice running) turn in a rainbow ring and gently pulse. The Scan and 'Look for to-dos' spinners do the same now.

- ✓ to-do
  - ✓ suggested
    - ✓ add
      - ✓ currently adds to my todo. I could do with the add to my todo (human shrug icon button) and add to finance todo (money icon you used lower on the form)
      - ✓ master checkbox for suggested, to untick/tick all in suggested
      - ✓ check boxes to tick/untick those in suggested
      - note: 'Add' is replaced by the shrug (mine) and the money (finance). With something ticked a bar appears with
        the same two buttons, 'Not needed' and 'Clear', for all the ticked ones at once.
  - ✓ todo (mine)
    - ✓ collapsable
      - ✓ default open
      - ✓ light green background
  - ✓ todo finance
    - ✓ collaspable
    - ✓ default collapsed
    - ✓ dark green background
    - note: the box for your own lines now sits above both lists. Adding your own finance line opens the finance list,
      so you see where it went; adding from the suggestions leaves it closed (its number goes up).

v 1.0.4

- ✓ to-do tab: finance / billing
  - ✓ change the 'add todo' to a person icon shrugging (for mine)
    - note: a drawn shrugging person (not an emoji, so it looks the same on every PC) next to the add box.
  - ✓ add a button, icon of money for todo finance (pile and floating down if possible in green)
    - note: a green banknote button. Pointing at it makes small green $ float down. A to-do added with it is a
      finance to-do: green edge and a banknote in front of the line. (A new column 'kind' on the to-dos: mine / finance.)
  - ✓ the open in outlook button -> can it be the purple gradient background
    - note: every Open button now has the purple of the menu.
  - ✓ suggested from emails
    - ✓ collapsable
    - ✓ default collapsed
  - ✓ todo section
    - ✓ collapsable
    - ✓ default open

- ✓ ask tab
  - ✓ suggested lists/items as buttons
    - ✓ order by
      - ✓ client (alphabetically)
      - ✓ ssp  (alphabetically)
      - ✓ (alphabetically)finance,
      - ✓ others
      - ✓ each section collapsable
      - note: 'finance' is a new type for a company (set under the cog). Publishers are with the clients; agencies,
        suppliers and other are under Others.
  - ✓ emails being listed
    - ✓ add in a smaller table the tags applied.
    - ✓ add a smaller delete bin icon next to the tag
    - ✓ add a small plus icon to the start
      - ✓ pop up to add tags from drop down/ text for new tags
      - ✓ whilst open change to '-' sign
    - note: a Tags column in every email list (Ask, and the reports under an SSP / client).

- ✓ for adding tags (many emails at once)
  - ✓ for each selected section which is showing as a collapsed atm; hidden when not selected
    - ✓ can there be a select all (for that section) check box to select/deselect and have the apply tags options there ?
      - note: each email list has a tick box per email and a select-all box in its header. When something is ticked a
        bar appears above that list (pick a tag or write a new one, 'Apply tag to them', 'Clear'); with nothing ticked
        the bar is hidden.
  - ✓ remove tag
    - ✓ on hover of the tag, show a bin icon edge of the tag. when clicked, remove the tag

- ✓ confirm where the tagging went, whether it can still be used
  - answer: v0's tagging is still in the old database cms_db and works in v0 (port 8770): 13 tag types, 2,887 tags
    on 1,196 emails (1,545 from rules, 1,338 from AnythingLLM, 1 set by you, 3 you rejected). v1 did not take it over:
    it started with an empty slate, and only the SSP / client list was seeded from the ssp / client rules. Yes it can
    be used: `python copy_from_v0.py tags` (in v1) puts the 13 tag names on the v1 list, and
    `python copy_from_v0.py email-tags` also puts v0's tags on the same emails. Not run yet - see question below.
    Auto-tagging in v1 (rules / AnythingLLM) is not built.

- ✓ list the outstanding steps that are still listed and not done so I can see and choose the next one to address.
  - answer: section 2 below (the same list was given in the reply).
- ✓ reorganise this md into more human grouped steps, older ones at the bottom
  - note: done - this layout. Nothing was removed, only moved and grouped (notes and answers kept as they were).
- ✓ also, let me know what the target and restraints (if any) i specified and you are following
  - answer: section 4 below.

==================================================================================================================
2. STILL OPEN (pick the next one)
==================================================================================================================

- A. Tags
  - add th primary emailled people as tags
    - answer (yours): don't remember writing it; probably mention the people in the 'to' part. Not built - you are
      checking how it works now, then say if you want the people on the 'to' line as tags.
  - bring over v0's 2,887 tags on 1,196 emails? (`python copy_from_v0.py email-tags`) - waiting for a yes
  - automatic tagging in v1 (rules or AnythingLLM) - not built; say if wanted

- ✓ B. Status per company
  - ✓ hold each client / ssp / others (companies): hold a summary of the current status
    - answer (yours): a suggestion by the LLM, with the option to add / change it yourself later.
    - note: built. Opening a company on the Ask tab shows a 'Status' box. 'Suggest from the latest emails' makes
      AnythingLLM (on this PC) read the last 8 emails with them (not reports) and write a short draft (about 25 s).
      The draft only fills the box: change it if you like, then Save. The box says 'suggested by AnythingLLM' or
      'written by you' and the date. Not automatic after a scan (say if wanted); asking again does not overwrite
      anything until you press Save.

- C. Tickets (Azure DevOps / Zendesk)
  - answer (yours): the credentials are not made yet; you will advise.
  - waits for the credential files (formats under 'Answered' in section 5): the ticket's real state (open / solved, who
    has it) - only the emails are read now
  - we (ie you) can use the anything llm to analyse the tickets - after the connection exists

- D. Finance and billing boxes
  - answer (yours): being processed in the other chat - ignore for now.
  - to connect the finance and billing boxes for
    - requests from clients
    - invoices requested by us
    - invoices requested by them
    - invoices for other things (running costs, food, utilities etc)
  - monthly finance cycle of billing: the billing steps themselves are not filled in - add them, or give me the steps
    and days

- E. BigQuery
  - answer (yours): based on credentials - see C.
  - connect to bq via credentials for a summary of revenues coming in
    - note some are slower than others at providing data
    - note - data can change over time
  - (the 'example' in section 3: ETL status, total revenues, site start/end dates, site text mapping, refresh pop up)

- F. Reports
  - answer (yours): most reports will not need checking, but one or two specials will need summarising and adding to the
    relevant ssps / clients.
  - analysing a report on request - not built (reports are only recorded and kept apart). When wanted: pick a report,
    AnythingLLM summarises it as a draft, you save it on the SSP / client (like the status).

- G. To-do suggestions
  - answer (yours): you will check them.
  - the first redo of the suggestions used the old wording by mistake (the stricter question had been overwritten);
    redone with the stricter question. Please look at what is suggested and say if it is still too much / too little.
  - the to-do is not closed by itself when the work is done - not built

- H. Summaries per SSP / client (your 'ideas' in section 1) - what is left
  - link the clients to their publisher under the cog (yours)
  - SSP live / used: how the ad tech section is read (yours)
  - revenue: BigQuery (E)
  - last invoices received: where the records will be
  - check the problems found on your real emails, and say if it lists too much or too little
- ✓ I. Translate email text to English (from your 'scan' step) - built in 1.0.7 (section 1)
  - since 1.0.10 a scan translates the new ones. Older ones: when you open them, or scan with more days back

- ✓ J. Why an email is on a company's list (from your 'scan' step) - built in 1.0.7 (section 1)

==================================================================================================================
3. GOALS (the aim, kept as you wrote them)
==================================================================================================================

- to connect requests to/from ssps (demand sources) and publishers (clients)
  - note: built so far - the emails (Ask), to-dos from emails, reports kept apart, tags by hand, a client's sites,
    problems from the emails.
- one place to find it all
- example (desired outcome at the end - not needed initially)
  - I ask about mobkoi
    - the results list
      - the current status in the etl (bq)
        - credentials will be in a file
        - config of the tables to check
        - ✓ lookup of ssps/publishers should be in the mysql
          - possible compare to bq and update if newer
        - looking for a structure to use those credentials and retrieve information
        - if checked recently --> ask whether refresh is needed (pop up check box?)
        - total revenues in the data_ssp_xxx table
        - for publishers/clients
          - there is a table of start/end dates of the sites for the publisher
          - there is a mapping for texts of the sites - can be listed in a collapsable form - default collapsed
      - summary of emails
        - ✓ emails that were sent from or to mobkoi direct - linked with a button to open, subject lines, date time
      - list of files/folders for the monthly billing process (just a title for a process to generate pdf invoices for the clients)

==================================================================================================================
4. TARGETS AND RESTRICTIONS I FOLLOW
==================================================================================================================

- restrictions: the list at the top of this file (no libraries where not needed; local MySQL only; Outlook via the
  logged-in client and Python; nothing from emails goes to Claude cloud; AnythingLLM with Qwen for analysing; a simple
  Python web page; tick done steps; small version steps; info md and change log).
- targets of v1 ('start again with a few targets'):
  - a front end where you ask about an SSP or a client and everything connected to it shows
  - data-driven report emails are recorded but not linked unless asked for
  - a to-do list of things to update or check, mainly driven by the emails (and a monthly finance cycle)
  - AnythingLLM / Qwen analyses only the emails that look like requests (about 7 s each)
  - the 'example' outcome in section 3 is the end goal, not needed at the start

==================================================================================================================
5. DONE EARLIER (newest first)
==================================================================================================================

- ✓ change title to CRM Massarius

- using my_sql
  - ✓ cms_db (if it can be renamed to crm ok; if not > no problem)
    - note: the database of this version (it was called cms_v1) is now crm_db. cms_db belongs to the old v0 and stays.
  - ✓ hold each client / ssp / others (companies)
    (the summary of the current status is open - section 2, B)

- todo - me (v 1.0.2 / 1.0.3)
  - ✓ look for todos -> errors
  - ✓ opening tab -> errors
  - ✓ adding manual todo -> errors
    - note: one cause for all three - the server was started before the To-do code was saved, so the new page was
      talking to old code. Restart it. The page now says so at the top when the server is behind.
  - errors
    - ✓ can you make them be in a div, pop up; located in the bottom left corner.
    - ✓ soft yellow background, red text
    - ✓ small x in the corner of the pop up to close/hide it
  - ✓ can you explain what you are doing here and what is missing, next steps ?
    - answer, what happens: each scan stores the emails in MySQL. Rules on this PC pick those that look like a request
      (not reports, newsletters, automatic mail or what we send out; ticket emails from Azure DevOps / Zendesk and
      Bert's and Stefania's are always taken). AnythingLLM (Qwen, on this PC) says whether something is needed and
      writes one line to do. You Add it or say Not needed. Nothing is changed in Outlook.
    - missing: the ticket's real state (open / solved, who has it) - only its emails are read; a to-do is not closed
      by itself; your billing steps; the finance / billing invoices; BigQuery; a status per company.
    - next steps proposed: 1. Azure DevOps and Zendesk connection  2. status per company  3. invoices in the
      finance and billing boxes  4. BigQuery revenue
  - to do in an email from bert, stefania or others via azure (email) or ticket or via zendesk (email)
    - note: the emails part is done (they were partly skipped as newsletters before)
    - ✓ let me know what you would need credentials wise to connect to azure --> I can make a credentials json to be utilised by a structure/class (thereby you wont need to access directly).
      - answer (taking 'azure' to be Azure DevOps work items): C:\dev\credentials\azure_devops.json
        {"organisation": "", "project": "", "token": ""}
        token = a personal access token for that one organisation only, scope Work Items: Read, nothing else.
      - Zendesk, if wanted too: C:\dev\credentials\zendesk.json
        {"subdomain": "", "client_id": "", "client_secret": ""}
        = an OAuth client (confidential, scope tickets:read) made by an admin; Zendesk is ending the old API tokens.
  - ive scanned back 60 days via the crm ui

- reports
  - your reports
    - ✓ make it 500px max height
    - ✓ collapsable
    - ✓ default collapsed

- ssps and clients button/page
  - ✓ move it under the settings page as a new tab

- v1 (the start of this version)
  - ✓ move the previoius version into a folder
    - ✓ allow it to be ran if required
  - ✓ new version to be in a folder
    - ✓ allow it to be ran if required -> different port
  - ✓ update the version number at the top of this md file
  - I want to start again this time I have a few targets
    - I would like a front end that I can request info about an ssp, or a client, and any information connected to that will show.
      - note: first part built - the emails. Tab 'Ask': type a name to see the emails from, to and copying them, with
        date, subject and Open. Cog > 'SSPs & clients': each one has its email domains / addresses. Started with 12 taken
        from the old ssp / client tag rules - please check them. Their to-dos show there too.
    - ✓ there are some emails that are data driven reporting. these can be analysed for info but are not to be linked unless specifically requested
      - note: new tab 'Reports' offers the subjects that keep coming from one sender (4 times or more) - you say which
        are reports. Those are kept apart from an SSP / client's emails, in a closed 'Reports' section. A monthly one
        can be marked from the email itself ('This is a report'). Analysing a report on request is not built yet.
    - ✓ I want to have a list of todo things to update or check
      - ✓ this will be mainly driven by the emails
      - monthly finance cycle of billing
        - note: tab 'To-do'. You can add your own lines, with 'every month' for the ones that come back (done = next
          month's appears). The billing steps themselves are not filled in: add them, or give me the steps and days.
    - ✓ I have anything llm and qwen installed and running
      - ✓ use for analysing the emails - I think you mentioned on the previous version its approx 5 secs per email
        - note: about 7 secs each in a try-out. About 38 emails of the last 7 days qualify, 316 of the last 60.
      - ✓ analyse only the emails that look like requests
        - ✓ there are emails that have static type subjects of the reporting --> record that there is a report but do not analyse unless requested

- ✓ answered questions (on emails)
  - ✓ had a thought or two on the emails.
    - ✓ if the attachments are being saved, yet the email is flagged as spam, these are ignored?
      - ✓ answer: the Junk folder is not read, so nothing from it is saved. An advert that reaches the inbox does have its
        attachments saved. In v1, 'Ignore' on a domain (cog > SSPs & clients) stops that for the domain from then on.
    - ✓ if there is a virus in a pdf, or other attachment, is the scanner reliant on outlook stopping these?
      - ✓ answer: yes, plus Windows Defender checking each file as it is written. The scanner has no virus check of its own:
        it saves only pdf / excel / picture files, marks them 'from the internet' and never opens or runs them.
