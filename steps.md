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
  - cd /d C:\Dev\GIT\CMS_Massarius\v1
    python server.py
    (page: http://127.0.0.1:8780 - in a NORMAL cmd, not 'Run as administrator': from an admin cmd the scans cannot
    reach Outlook)
  - net start MySQL80

  - the old version, only if you want it
    - cd /d C:\Dev\GIT\CMS_Massarius\v0
      python server.py
      (page: http://127.0.0.1:8770)

version: v 1.0.5

How this file is laid out: newest requests first, then what is still open (grouped by subject), then the goals,
then what was done earlier (older at the bottom).

==================================================================================================================
1. NEWEST REQUESTS (newest first)
==================================================================================================================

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

==================================================================================================================
3. GOALS (the aim, kept as you wrote them)
==================================================================================================================

- to connect requests to/from ssps (demand sources) and publishers (clients)
  - note: built so far - the emails (Ask), to-dos from emails, reports kept apart, tags by hand.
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
