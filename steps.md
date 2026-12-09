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

version: v 1.0.3

- had a thought or two on the emails. 
  - if the attachments are being saved, yet the email is flagged as spam, these are ignored?
    - answer: the Junk folder is not read, so nothing from it is saved. An advert that reaches the inbox does have its
      attachments saved. In v1, 'Ignore' on a domain (cog > SSPs & clients) stops that for the domain from then on.
  - if there is a virus in a pdf, or other attachment, is the scanner reliant on outlook stopping these?
    - answer: yes, plus Windows Defender checking each file as it is written. The scanner has no virus check of its own:
      it saves only pdf / excel / picture files, marks them 'from the internet' and never opens or runs them.

- v1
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

  - ssps and clients button/page
    - ✓ move it under the settings page as a new tab
  
  - reports
    - your reports
      - ✓ make it 500px max height
      - ✓ collapsable
      - ✓ default collapsed

  - todo - me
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
      - we (ie you) can use the anything llm to analyse the tickets
    - ive scanned back 60 days via the crm ui 
  - todo finance/billing
  
  - ✓ change title to CRM Massarius
  - confirm where the tagging went, whether it can still be used
    - add th primary emailled people as tags
    - to connect requests to/from ssps (demand sources) and publishers (clients)
    - one place to find it all
    - to connect the finance and billing boxes for 
      - requests from clients
      - invoices requested by us
      - invoices requested by them
      - invoices for other things (running costs, food, utilities etc)
    - connect to bq via credentials for a summary of revenues coming in
      - note some are slower than others at providing data
      - note - data can change over time

  - using my_sql
    - ✓ cms_db (if it can be renamed to crm ok; if not > no problem)
      - note: the database of this version (it was called cms_v1) is now crm_db. cms_db belongs to the old v0 and stays.
    - ✓ hold each client / ssp / others (companies)
      - hold a summary of the current status
        - question: should the status be a few lines you write yourself, one written by AnythingLLM from their latest
          emails, or both?
      
  - ask
    - suggested lists/items as buttons
      - order by 
        - client (alphabetically)
        - ssp  (alphabetically)
        - (alphabetically)finance, 
        - others
        - each section collapsable
    - emails being listed
      - add in a smaller table the tags applied. 
      - add a smaller delete bin icon next to the tag
      - add a small plus icon to the start
        - pop up to add tags from drop down/ text for new tags
        - whilst open change to '-' sign