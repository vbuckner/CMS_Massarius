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
  - cd /d C:\Dev\GIT\CMS_Massarius
    python server.py
    (in a NORMAL cmd, not 'Run as administrator' - from an admin cmd the scans cannot reach Outlook)
  - net start MySQL80

  - To reclassify/tag all emails -- note takes approx 2 hours, may be more (so plug in)
    - python scan.py --retag all --log logs/scan.log

version: v 0.0.14

- ✓ info icon
  - ✓ ccs 
    - ✓ letter i in white text, 
    - ✓ light blue background, 
    - ✓ looks like a circle, 
    - ✓ border of dark gray 1 pixel
    - ✓ on mouse hover
      - ✓ glow the blue (shadow?)
    - ✓ on click toggle
      - ✓ pop up info - see section where required
      
- ✓ prodcue a webpage
  - ✓ title : CMS Massarius
    - ✓ version number in smaller text after
    - ✓ info button
      - CMS Thoughts for Massarius, via email scanner
        possibly a brain type interface
        can run agents
  
  - ✓ tabs
    - ✓ can these by async, one div hidden another opened?
    - ✓ move emails section to after scan section in the menu
    - ✓ make menu items full buttons via css
      - ✓ 3d standing out unless its selected, then sunken
      - ✓ light purple colouring
        - ✓ is it possible to fade slightly lighter, via gradient, and back
        - ✓ put the gradient at a 75 degree angle from x axis, approx 24px in from the left (try and i will advise if its needs changing with more lines)

- Scan tab
  - ✓ Scan
    - ✓ set this as the default open on webpage
    - ✓ pick mailboxes (from config/settings.json), days back, tag the new emails
    - ✓ scan now
    - ✓ tag untagged emails
    - ✓ button to clear all assigned tags to the date range and re-calc/re-assign
    - ✓ log of the scans
      - ✓ allow collaspable
      - ✓ add a status
        - ✓ a css circle indication
        - ✓ gradient center at X 75% x Y 75%
      - ✓ gray default
    - ✓ button --> clear log
      - ✓ bin icon
  - ✓ Scan -> clear log button
    - ✓ clears the div with the log information / if this is a file, erases the contents of the file
    - ✓ this still isnt available -- please add it
      - note: it was there as a small grey bin at the far right of the Log bar; now a labelled 'Clear log' button
        right next to 'Log'. It empties logs/scan.log (asks first; the previous contents are kept once as scan.log.bak).
  - ✓ when scanning, next to log collapsable text -> add an css that is spinning balls that change through the rainbox colours as they circle. 
    - ✓ hide once complete
    - ✓ auto swap to emails tab
  - ✓ scan > scan section
    - ✓ mailboxes on the left in div - same width as now
    - ✓ days back, tag new emails and 'scan now' button on the right in a div fills rest of space
    - ✓ extra button next to scan -> 'summarise'
      - ✓ reads current tags and held emails for x days back selected until now
      - ✓ remakes summary
      - ✓ makes available on the drop down of summaries
      - ✓ whilst running, spin the spinner
        - ✓ randomly pick as a diamon, a box or a circle
        - ✓ as it 'rotates', enlarge the icon slightly
        - ✓ gimme a preview in the notes you make please
          - preview: http://127.0.0.1:8770/web/spinner-preview.html (all three, large and at actual size)
            used for every run (scan, summarise, tagging), not only summarise
  - scan > tagging 
    - the section about tagging and the two buttons plus checkbox
  - ✓ Tag untagged emails
    - ✓ Claude... expand on what this button does/is meant to do
      - answer: it tags only the emails WAITING for tags - ones sent back with 'Tag again' on an email,
        or scanned with 'Tag the new emails' unticked. Emails that already have tags are not touched,
        and it does not read outlook. Renamed on the page to 'Tag waiting emails' (with the number waiting).
  - ✓ Newly added button to clear tags
    - ✓ for the date range, clear all tags 
    - ✓ --> unless these are always recalculated, in which case I need to tweak the rules that the llm is applying...
      - answer: tags are NOT recalculated on their own: only new emails get tags (rules first, then anything llm).
        The llm decides from the tag list + each tag's description (Settings > Tags), the rules from sender patterns
        and subject keywords. So: change the descriptions / rules, then 'Clear tags & tag again' for the days to redo.
        Your own kept / added / rejected tags stay, unless 'also clear my own tags' is ticked.
  - ✓ before a scan section - can there be a status icon then the 'before a scna: ...' text - and have it collapsed. 
  - ✓ before it is set, use the turning icon.
  - ✓ add a note to the top to "start mysql db and anything llm before running a scan"
    - ✓ for each step add an info i pop up with the commands to be copied      
      - each step also shows a live green / red dot (MySQL, AnythingLLM, Outlook, server in a normal cmd)

- Emails tab
  - ✓ Emails
    - ✓ filters: account, tag (or no tag), search subject / sender
    - ✓ list: received, account, from, subject, tags - 100 per page, newer / older buttons
      - ✓ two light greys alternatiing per row
    - ✓ click an email: from, to, cc, sent on, received, folder, attachments, body
    - ✓ tags on the email
      - ✓ dashed = set by the scan: ✓ keep it, × not this tag (the scan will not add it again)
      - ✓ filled = yours: × remove
      - ✓ struck through = rejected: ↺ undo
      - ✓ add a tag from the list
    - ✓ open in outlook button (outlook marks the email as read)
    - ✓ tag again button
    - ✓ default show the filters, do not show emails
    - ✓ have a div for summary
      - ✓ choose from the last two weeks
      - ✓ list all those scans in a combo
      - ✓ on select
        - ✓ render the information in an async div within the div for summary
          - ✓ max height 400px
          - ✓ scrollable
  - ✓ for the account column, the text of the account can be 60% of normal font
  - ✓ option to close the email preview, or make it thinner
    - both: thinner by default, a Wider / Thinner button (remembered) and x to close
  - ✓ move the tags to the first column
  - ✓ harder option - when reselecting a email at the top (summary section) can the drop down filters be reset to all ?
  - ✓ I am finding the summary not as much use as I thought
    - ✓ alternate grouping, colour background slightly
    - ✓ collapse sections
    - ✓ add number of emails to the collapsed titles
    - ✓ my account - where my name is mentioned in the email body (from the sender, not forwarded part) 
      - ✓ group and have opened (not collapsed)
    - ✓ data tagged emails (they are usually reports) 
      - ✓ placed last in the summary
    - ✓ invoices
      - ✓ from us (massarius) can be collapsed - lower down, just abot data
      - ✓ from others - collapsed but grouped and higher up
    - ✓ billing account (collapsed)
      - ✓ questions on invoices from clients
    - ✓ other finance info grouped
      - note: the group rules are in config/settings.json under "summary": myNames (Vincent), ourDomains
        (massarius.com), dataTags (data, dashboard - there is no 'data' tag yet), invoiceTags, billing / finance account.
        Order: my account (open), invoices to us, billing, other finance, other, invoices from us, data / reports (last).
        The name is only looked for in the sender's own text (cut off at From: / Van: / -----Original Message----- etc).

- Settings (cog)
  - ✓ Settings
    - ✓ use a cog icon in a button
    - ✓ right align the button
    - ✓ sub menu item of the Tags
      - ✓ Tags
        - ✓ edit tag, description, sender patterns, subject keywords, order, active
        - ✓ add a tag
        - ✓ number of emails per tag
        - ✓ only problem I had was swapping to the other tab and back lost the entered yet not saved details. async should fix that
        - ✓ option to cancel and remove the line not yet saved
        - ✓ colour the saved lines in very light green
        - ✓ and adjustments/dirtying the row, change to orange, inclduing the new row.
        - ✓ have a second add tag button at the top -> jumps to the bottom and creates like the current button does
        - ✓ option for dark mode
          - ✓ css separate?
            - answer: yes - web/dark.css only swaps the colours; Settings > Display: light / dark / same as Windows

- Actions
  - ✓ email scanner (scan.py)
    - ✓ mailboxes: vincent@massarius.com, Massarius | Billing, Massarius | Finance - read only
    - ✓ inbox with its sub folders + sent items, last x days
    - ✓ my_sql cms_db
      - ✓ emails: account, from, to, cc, sent on, received, subject, body, attachments, folder, outlook link
      - ✓ lookup_tags: internal, ssp, client, dashboard, invoice, newsletter + their rules
      - ✓ email_tags: auto (the scan's) / manual (yours) / rejected
    - ✓ emails already stored are refreshed, their tags are kept
    - ✓ auto tagging: rules first, then anything llm (qwen, local)
    - ✓ open an email from a link: http://127.0.0.1:8770/open/<id>
    - ✓ scheduled task "CMS Massarius scan": 09:00 and 17:00, 1 day back
    - ✓ python scan.py --retag untagged (or all): tag again without reading outlook
    - ✓ on scan
      - ✓ produce a summary of the last run (usually day)
        - ✓ hold in a table - scan info
          - ✓ scan date/time
          - ✓ filters (number of days etc)
        - ✓ hold in a table - scan details
          - ✓ summary line(s)/row(s)
        - ✓ not sure how yet, but flag those that sound important to appear in the summary
          - ✓ experiment with anything llm and a request may be.. not too important yet
        - ✓ catch any errors
          - ✓ summarise the error
            - ✓ collapse the error details - clickable to open and see
            - ✓ highlight in red on the log
          - ✓ suggest action(s) to clear up
            - ✓ if mysql isnt runnging - suggest running
            - ✓ if outlook library is erroring, etc
      - ✓ whilst running
        - ✓ can the current place its running be held to be included in the error
          - ✓ example. opening outlook -> breaks or opens , reads emails but llm fails... or writing to my_sql fails... so it can assist in fixing it
          - ✓ reason > currently the scan is erroring
      - ✓ once complete, async refresh the combo list in the emails
      - ✓ status of the scan
        - ✓ running -> orange
        - ✓ ran > passed -> green
        - ✓ ran > errored -> red

  - ✓ new addition to check for in emailed data
    - ✓ there are contracts being sent and questions asked
    - ✓ I would like these to be fairly high in the summary, in their own section
      - ✓ any amendments listed
      - ✓ anything that is waived, withheld, no paid or extra paid, highlighted as an action
        - note: summary group 'Contracts and payment actions' (2nd, open). In it: emails with the new 'contract' tag or a
          contract word in the subject / attachment names, or anything waived / withheld / not paid / paid extra
          (English + Dutch, sender's own text only). Anything llm also lists amendments / actions for new or re-tagged emails.
  - ✓ in billing, finance and my emailbox there may be the same email, if the summary is already in one, it doesnt need to be rechecked again - i am not sure whether you can flag that as already seen in a different box and attach as a field in the my sql db?
    - answer: yes - the same email has the same Message-ID in every mailbox. cms_db emails now has duplicate_of (the
      first copy stored) and also_in (the other mailboxes). A copy takes over the first one's tags and findings (anything
      llm is not asked again); the summary shows it once with 'also in', or in 'Already seen' if an earlier scan had it.

  - bug
    - ✓ almost all emails are being flagging internal
      - ✓ even when from external
      - note: internal is now decided by the sender's address only (the tag's sender patterns); anything llm is no
        longer offered it. A colleague's reply to an outsider is internal.
  - more features
    - ✓ there are a few emails in finance that are adverts disguised as data reports
      - ✓ not sure you can find those, is there a way I can say with a weighted % whether the source is likely to be an advert ?
      - note: Settings > Adverts lists senders with your %. A sender the scan reads as advertising (anything llm, or
        your 'advert' tag) is added at 50 %; your figure is never changed. From 50 % their emails go in the 'Adverts'
        group at the bottom of a summary. 0 % = not an advert.
    - ✓ for attachments
      - ✓ can you save pdfs and excels into a folder structure ? 
      - ✓ pictures too but signature pictures arent required, just screenshot pics
      - note: saved by the scan to C:\Dev\CMS_attachments\<mailbox>\<yyyy-mm>\ (settings.json). Pictures only from
        screenshot size on (150 px high and about 500 x 300), so small logos / banners are left out - not perfect.
        The same file is saved once. The email preview lists the saved files.
    - ✓ for scans results (emails)
      - ✓ redo the layout
        - ✓ scan summary drop down (the last two days)
        - ✓ start date + calendar chooser (pop up)
        - ✓ end date + calendar chooser (pop up)
        - ✓ show results button
          - ✓ can the results of the scans be shown via the date range?
          - ✓ in the claude window, show the structure of the held results (I think they are by summary group)
        - ✓ button or combo async refreshes the summary box (underneath) (div 400px, font 90%)
        - ✓ selecting an item shows the emails (as is now) with filters (as its now) in a div, scrollable, 600px high?
        - note: results by date go by the day the email was received, all mailboxes. Selecting an item jumps to that
          email in the list below, as before.

