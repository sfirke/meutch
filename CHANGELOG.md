# Changelog

Stay up on what's happening with Meutch. Improvements are constantly pushed to the main instance at https://meutch.com - this lets you know what changed since the last time you logged in.

# 2027

## January 2027

### Features

**Major**:
- You can report a post, message, circle or person that breaks the rules. Look for the small Report link. Meutch's admins review each report, and nobody is told who reported them ([#672](https://github.com/sfirke/meutch/pull/672)).
- Meutch's admins have a page for reviewing reports. They can remove a post that breaks the rules, which emails its author the reason, and can fix the details of any circle ([#673](https://github.com/sfirke/meutch/pull/673)).
- Backend code to enable the work-in-progress mobile app to send push notifications. ([#665](https://github.com/sfirke/meutch/pull/665)).

### Bug fixes
- The activity log now has a cleanup command that deletes entries after 90 days, as the privacy policy says ([#671](https://github.com/sfirke/meutch/pull/671)).

### API Development
- Added `PUT` and `DELETE /api/v1/me/push-device` to turn push notifications on or off for a login session, and `push_replaces_email` in `/api/v1/me/settings` ([#665](https://github.com/sfirke/meutch/pull/665)).
- Added `POST /api/v1/items/<id>/share-link` and `GET /api/v1/items/shared` so the mobile app can make and open 30-day links to loan items. ([#660](https://github.com/sfirke/meutch/pull/660)).
- Added `POST /api/v1/reports` for reporting a post, message, circle or person ([#672](https://github.com/sfirke/meutch/pull/672)).

# 2026

## December 2026

### Features

**Minor:**

- Circle admins can include a message when they reject a request to join, for example to suggest starting a circle closer to home. It's shown as coming from the circle's admins ([#655](https://github.com/sfirke/meutch/pull/655)).
- When a circle admin approves or denies a request to join, the reply now comes from Meutch on behalf of the circle's admins, not from the admin who clicked. It's labeled as an automated message. The person asking no longer sees who decided, and the admin's inbox stays clear ([#654](https://github.com/sfirke/meutch/pull/654)).
- The email telling you whether your request to join a circle was approved or denied now says so once, instead of repeating it in a status box. It also no longer ends with "Thank you for using Meutch!" ([#657](https://github.com/sfirke/meutch/pull/657)).
- The public pages are plainer and more specific. The homepage explains borrowing with a real-life example instead of a row of icon cards, and shows the sample feed right at the top. How it works, About and the page about confirming your email have fewer boxes and shorter text. Meutch's tagline is now "Borrowing is better" ([#652](https://github.com/sfirke/meutch/pull/652)).
- Improve conversation select in the messaging view. The Select button is gone, now you tap an avatar, like on Gmail or Fastmail. Once one is selected, tapping other rows adds them, and shift-click selects a range ([#633](https://github.com/sfirke/meutch/pull/633)).
- The digest email is easier to skim. Each section heading says what happened ("Giveaways posted", "Requests found") and each line is just the item and who posted it. Items without a photo no longer show the placeholder patch. Your own giveaways, requests and loans now appear too, marked "you", so you can see your post went out ([#625](https://github.com/sfirke/meutch/pull/625)).

### Bug fixes
- Resetting your password now signs you out of the mobile app on every phone, so a lost phone doesn't stay signed in ([#666](https://github.com/sfirke/meutch/pull/666)).
- In the mobile app, messages and loan requests no longer say "just now" for hours after they were sent. The API now includes the timezone with every time it sends ([#658](https://github.com/sfirke/meutch/pull/658)).
- A message sent with a request to join a circle is no longer refused as too long when it has line breaks and is just within the 500-character limit ([#656](https://github.com/sfirke/meutch/pull/656)).
- If saving a change failed partway, a circle, profile photo or item could be left pointing at an image that had already been deleted. This could happen when a circle was deleted after its last member left, when a circle's or profile's image was changed or removed, or when an account was deleted. Old images are now only removed once the change is saved. A new image that fails to upload no longer wipes out the old one. The "your account was deleted" email is now only sent once the deletion is saved ([#639](https://github.com/sfirke/meutch/pull/639)).
- Leaving a circle as its last member now deletes the circle as intended. Before, it failed with an error if anyone had ever asked to join the circle ([#637](https://github.com/sfirke/meutch/pull/637)).
- On a phone, the menu now slides in from the side and closes when you tap anywhere outside it, instead of staying open until you tapped the menu button again. That tap only closes the menu, so it no longer opens whatever was underneath ([#636](https://github.com/sfirke/meutch/pull/636)).

### API development
- `POST /api/v1/circles/<id>/join-requests/<id>/reject` accepts an optional `message` for the person who asked to join ([#655](https://github.com/sfirke/meutch/pull/655)).
- Added `GET /api/v1/categories/<id>/items` and `GET /api/v1/tags/<id>/items` so the mobile app can list the items in a category or with a tag, like the website ([#659](https://github.com/sfirke/meutch/pull/659)).
- `GET /api/v1/messages/<id>` now returns `can_reply`, which is false for automated messages. Replying to one returns a 400 ([#654](https://github.com/sfirke/meutch/pull/654)).
- Added `GET /api/v1/circles/<id>/join-requests` so circle admins can review pending join requests in the mobile app. Circle details now also say whether the circle has a location ([#637](https://github.com/sfirke/meutch/pull/637)).
- `POST /api/v1/auth/register` now requires `age_confirm: true`, the same age confirmation the website's sign up form asks for ([#642](https://github.com/sfirke/meutch/pull/642)).
- Added `GET /api/v1/circles/recommendations` so the mobile app can suggest circles to join during onboarding, ranked the same way as the website (nearby regional circles first), with the join button label and a short summary of what members are sharing ([#642](https://github.com/sfirke/meutch/pull/642)).
- `GET /api/v1/circles/<id>` now shows a secret circle to a signed-in member who isn't in it yet, like the website does when someone opens a shared link, so they can ask to join. They see the circle but not its members, and secret circles still never appear in any list or search ([#642](https://github.com/sfirke/meutch/pull/642)).
- When someone can't see a circle's member list, `GET /api/v1/circles/<id>` now returns `null` for `members_total`, `members_page` and `members_pages` instead of 0, so a hidden list can't be mistaken for an empty one. `member_count` still gives the circle's size ([#643](https://github.com/sfirke/meutch/pull/643)).

## November 2026

### UI Redesign
- Meutch has a whole new look, inspired by cut paper and visible mending. New fonts, colors, buttons and cards run through every page, from the home feed, Find and item pages to messages, circles, profiles, forms and the previews people see when they open a shared link ([#591](https://github.com/sfirke/meutch/pull/591), [#595](https://github.com/sfirke/meutch/pull/595), [#596](https://github.com/sfirke/meutch/pull/596), [#597](https://github.com/sfirke/meutch/pull/597), [#598](https://github.com/sfirke/meutch/pull/598), [#600](https://github.com/sfirke/meutch/pull/600), [#603](https://github.com/sfirke/meutch/pull/603), [#604](https://github.com/sfirke/meutch/pull/604)).
- It's easier to use on a phone. Tap anywhere on a card or circle to open it, filter the home page with chips you can combine, see each form error right next to its field, and confirm things in proper dialogs ([#595](https://github.com/sfirke/meutch/pull/595), [#598](https://github.com/sfirke/meutch/pull/598), [#600](https://github.com/sfirke/meutch/pull/600), [#603](https://github.com/sfirke/meutch/pull/603), [#607](https://github.com/sfirke/meutch/pull/607)).
- Links to Meutch shared by text message, Slack and other apps show a new preview card in the new look, instead of an all-orange square that some apps paired with a second, slightly different orange. Shared items, circles and requests without a photo get the same card ([#609](https://github.com/sfirke/meutch/pull/609)).
- Items without a photo show a stitched teal patch instead of a stock picture of mountains ([#602](https://github.com/sfirke/meutch/pull/602)).
- The wording is simpler and consistent: sentence case everywhere, "Sign up" and "Log in", requests are "found" rather than "fulfilled", and giveaways no longer say "free", because everything on Meutch is free ([#597](https://github.com/sfirke/meutch/pull/597), [#600](https://github.com/sfirke/meutch/pull/600), [#603](https://github.com/sfirke/meutch/pull/603), [#607](https://github.com/sfirke/meutch/pull/607)).

### Features
**Minor**:
- The homepage now shows roughly how much money Meutch members have saved by borrowing and rehoming things instead of buying them, and the estimated emissions that avoided. The numbers are estimates made from each item's description and photos, and there's a link to a write-up of how they're worked out ([#617](https://github.com/sfirke/meutch/pull/617), [#620](https://github.com/sfirke/meutch/pull/620), [#623](https://github.com/sfirke/meutch/pull/623)).

### API development
- Added `GET /api/v1/messages/unread-count` so the mobile app can show how many unread messages you have as soon as you log in, without loading the inbox first. It's the same count as the web navbar ([#610](https://github.com/sfirke/meutch/pull/610)).
- Added `GET /api/v1/announcements/current` and `POST /api/v1/announcements/<id>/dismiss` so the mobile app can show the same announcement banner as the website and let you dismiss it. Dismissing on either one hides it on both ([#621](https://github.com/sfirke/meutch/pull/621)).

### Developer Experience

- Removed the old standalone Create Circle page at `/circles/create-circle`. This was dead code; nothing had linked to it since March 2026, when circles were already being created from the Create tab on the Circles page ([#601](https://github.com/sfirke/meutch/pull/601)).
- The migration check that runs before pushing and in CI now also fails when the database migrations have more than one latest version, which happens when two branches each add a migration. Before, this only surfaced after merging ([#584](https://github.com/sfirke/meutch/pull/584)).

### Bug fixes
- The Share button no longer shows on requests that have been found or have expired, or on giveaways that are pending pickup or already claimed, since a shared link to them no longer leads anywhere useful ([#626](https://github.com/sfirke/meutch/pull/626)).
- When an admin posts an announcement, the end date picker no longer offers dates before the start date, and the form says so right away if an earlier end date is typed in, instead of only after posting ([#615](https://github.com/sfirke/meutch/pull/615)).
- Tapping a button twice no longer sends the same message twice. After you submit a form anywhere on the site, extra taps are ignored until the page finishes loading ([#585](https://github.com/sfirke/meutch/pull/585)).
- Emails about a loan extension request now say what they are in the subject line: "Extension Request", "Extension Approved" or "Extension Denied", instead of "Loan Request Approved". Due date reminder emails now mention that you can request an extension from the loan page ([#508](https://github.com/sfirke/meutch/pull/508)).

## October 2026

### Features
**Minor**:
- Admins can post a short announcement that shows as a banner at the top of every page for logged-in members, who can close it once they've seen it. Closing it on one device hides it on your others too ([#586](https://github.com/sfirke/meutch/pull/586)).
- When users create a public giveaway or request, they are prompted to share it outside of Meutch ([#571](https://github.com/sfirke/meutch/pull/571)).
- Community Activity keeps showing a "lent out" entry after the item has been returned, for 30 days from when the loan was requested. Before, it disappeared as soon as the loan was marked returned ([#544](https://github.com/sfirke/meutch/pull/544)).
- The profile page is easier to get around. The "My Activity" tab is now called "Loans & Requests", matching the menu, and its count badge is gone. On My Items, your lending items come before past giveaways, which are tucked into one line you can click to open. Empty lists now have a button to list an item or create a request ([#547](https://github.com/sfirke/meutch/pull/547)).
- Community Activity shows giveaways that have been given away again, for 7 days after the handoff, so the feed better reflects how much is happening. They appear as a small one-line entry ("Jane gave away Kids bike") rather than a full card, and the "Show given-away giveaways" filter still turns them off ([#537](https://github.com/sfirke/meutch/pull/537)).
- You can now change your first and last name: go to your profile, open the About Me tab and click "Edit Profile". The sign-up form also now says that other users will see your name and that you can change it later. Name changes are recorded in the activity log, including the old name, and the privacy policy now says that log entries can hold details like this ([#539](https://github.com/sfirke/meutch/pull/539)).
- The menu at the top is tidier. Home, Find, Circles and Messages sit together, and everything about your account is under your name: your items, your loans and requests, your profile, settings, How it works and Log out. On a phone these all show as one list when you open the menu, and the menu button has a red dot when you have unread messages or pending circle requests ([#543](https://github.com/sfirke/meutch/pull/543)).
- There's now a "Create" button at the top of every page for listing an item or creating a request, so you no longer have to go back to the home page to add something. On a phone it's the round "+" next to the menu button. The home page's own create buttons are gone since this replaces them ([#546](https://github.com/sfirke/meutch/pull/546)).

### Bug fixes
- Times shown on the site now have the right timezone label for their date. Before, the label always matched today, so in October a December time was marked EDT instead of EST. The times themselves were already correct ([#588](https://github.com/sfirke/meutch/pull/588)).
- A giveaway can now only be handed to someone who has asked about it: a member who is on its list of interested people, or who already has a conversation with you about that item. Before, the manual selection step did not check this ([#563](https://github.com/sfirke/meutch/pull/563)).
- Deleting an account now signs it out everywhere. Before, a deleted account could stay signed in on the website or in the mobile app, and could still be logged into afterwards. Deletion now ends every session on every device, the old password and any password-reset or confirmation links stop working, and a deleted admin loses admin access ([#562](https://github.com/sfirke/meutch/pull/562)).
- After you log in or confirm your email, Meutch now only sends you on to one of its own pages. Before, a specially made link to the login or sign-up page could send you to a different website afterwards ([#560](https://github.com/sfirke/meutch/pull/560)).
- The circle filter on Find, and the matching `circles` filter on `GET /api/v1/items`, now only applies to circles you belong to. Before, a hand-edited link naming another circle could list that circle's items; opening those items was already blocked. A malformed circle value in a Find link no longer causes an error page.
- A request now stays in your profile, the Community Activity feed and the circle counts through its whole expiration date. Before, it disappeared from those lists at the start of that day even though it could still be opened and answered ([#555](https://github.com/sfirke/meutch/pull/555)).
- On your profile, clicking to the next page of your active requests now shows that page. Before, it jumped back to the My Items tab ([#553](https://github.com/sfirke/meutch/pull/553)).
- The headline, text and buttons at the top of the landing page are no longer dimmed. A dark overlay meant for the background was painting over them ([#590](https://github.com/sfirke/meutch/pull/590)).
- Community Activity now shows the right initials for people without a profile photo: Maya Chen shows "MC". Before, it used the first two letters of the name, "MA" ([#590](https://github.com/sfirke/meutch/pull/590)).

### API development
- Added `GET /api/v1/users/<id>` endpoint to retrieve a member's public profile, shared circles, and why access was granted; denied and unknown ids return 404. Nested users in item, message, circle, and request responses now include a `profile_viewable` flag so the mobile app knows which names to make tappable ([#517](https://github.com/sfirke/meutch/pull/517)).
- Added `POST /api/v1/conversations/bulk-mark-unread` and `POST /api/v1/conversations/bulk-unarchive` endpoints so the mobile app can mark conversations unread and move them out of the archive, matching the web inbox's bulk actions. Mark-unread flips only the latest message you received in each conversation and returns how many were marked ([#549](https://github.com/sfirke/meutch/pull/549)).
- The conversation archive, unarchive, bulk and mark-all-read endpoints under `/api/v1/conversations` no longer include `"status": "ok"` in their responses; the HTTP status already says so. The single archive and unarchive routes return `is_archived`, and every bulk route returns a count of the conversations the action applied to, which stays the same if the request is repeated. A missing, empty or malformed `conversation_ids` now gets the standard 422 validation error instead of a 400 or a server error ([#551](https://github.com/sfirke/meutch/pull/551)).
- `GET /api/v1/me/items` accepts a `kind` filter (`lending`, `active_giveaways`, or `past_giveaways`) matching the sections of the profile's My Items tab, and the profile page now shares the same query code. Added `GET /api/v1/me/requests?status=active|fulfilled` for the member's own requests, mirroring the Loans & Requests tab. `GET /api/v1/me/loans` lists pending requests before active loans, and loan responses now say whether the other member's profile can be opened ([#554](https://github.com/sfirke/meutch/pull/554)).
- `POST /api/v1/items` accepts an optional `creation_token`, so a retried create after a timeout returns the item already made instead of posting a duplicate, and `PATCH /api/v1/items/<id>` can change images in the same atomic multipart request as the item fields, so the mobile app's item edits either fully save or not at all. An unknown `category_id` now returns a clear "Choose a category." validation error instead of a server error ([#557](https://github.com/sfirke/meutch/pull/557)).
- `GET /api/v1/circles` and `GET /api/v1/circles/<id>` now report how far away a circle is in the same ranges the website shows, instead of a figure to the hundredth of a mile. `distance_miles` is still a number but is now the lower end of the range (0, 1, 2, 5, 10 or 25), and a new `distance` field carries the label, such as "2-5 mi", in the same form the feed uses. The `radius` filter on `GET /api/v1/circles` now accepts only the distances the website's circle search offers (5, 10, 25, 50 or 100) ([#561](https://github.com/sfirke/meutch/pull/561)).
- Borrowers can now ask for more time on a loan through `POST /api/v1/loans/<id>/extension-requests`, and owners answer with `POST /api/v1/loan-extension-requests/<id>/approve` or `/deny`, the same as on the website. Loan lists, loan details and a conversation's active loan now include any pending extension request so the mobile app can show it; item details do not, since others can see that loan and the borrower's note is private. A loan request with a start date in the past is now rejected, as it is on the website ([#565](https://github.com/sfirke/meutch/pull/565)).

### Developer Experience
- Added `STYLE_GUIDE.md`, which describes the look the site is moving to and should be followed for any UI change ([#590](https://github.com/sfirke/meutch/pull/590)).

## September 2026

### Features
**Minor**:
- When answering a request, there's now an option to click "I have this item" and then choose or list it. This work also displays the full details of a request above the message box on every compose page for easy reference ([#412](https://github.com/sfirke/meutch/pull/412)).
- Borrowers can now request more time on a loan instead of having to talk the owner into changing the date. ([#493](https://github.com/sfirke/meutch/pull/493)).
- Admins have a new Activity tab showing sign-ins, sign-outs, registrations, email confirmations and password resets, with the IP address and browser for each. Failed sign-ins show the email as typed, so typos are easy to spot. Entries are deleted after 90 days, and the privacy policy describes the log ([#489](https://github.com/sfirke/meutch/pull/489)).

### Security
- **Spam protection**: The sign-up form now limits how many times it can be submitted from one connection in an hour. This slows down scripts creating fake accounts, which also sent confirmation emails to people who never signed up ([#495](https://github.com/sfirke/meutch/pull/495)).
- **Spam protection**: The sign-up form now turns away submissions that look automated: ones that fill in a hidden field people never see, or that come back within a few seconds of the page loading. If this ever catches a real person, submitting the form again works ([#496](https://github.com/sfirke/meutch/pull/496)).
- **Spam protection**: The link in the confirmation email now opens a page with a "Confirm my email" button, and your address is confirmed when you click it. Before, just opening the link confirmed the account, so the link scanners many workplace email systems run could confirm an account nobody actually signed up for ([#497](https://github.com/sfirke/meutch/pull/497)).
- **Spam protection**: Sign-ups now turn away names that look machine-generated, like "ZspMSWgBftjwEHvOnFjWgHCn". The check only looks for patterns real names never have, such as a jumble of capital letters in the middle of a word. It was tested against about 51,000 real names from around the world and blocked none of them ([#502](https://github.com/sfirke/meutch/pull/502)).
- **Spam protection**: The "forgot password" and "resend confirmation email" forms now limit how many times they can be submitted from one connection in an hour, the same as the sign-up form. Both forms send an email to whatever address you type, so without a limit either one could be used to send somebody the same email over and over. The "forgot password" form also now says the same thing whether or not that address has an account, so it can no longer be used to find out who has one ([#500](https://github.com/sfirke/meutch/pull/500)).
- Bumped Python version and the software libraries it's built on, closing a batch of publicly known security flaws. New and changed passwords are now stored with a stronger scrambling method, and existing passwords keep working as they are. Photo uploads now only accept the image types the site advertises (JPEG, PNG, GIF, BMP and WebP), so an unusual file type renamed to `.jpg` is turned away before it is ever opened ([#518](https://github.com/sfirke/meutch/pull/518)).

### Bug fixes
- When an owner changed the dates on a loan that was still pending (not yet approved), the borrower got an email titled "New Loan Request" about their own request, instead of one saying the dates had changed ([#509](https://github.com/sfirke/meutch/pull/509)).
- When you offer one of your items in answer to a request, the item's photo above the message box now shows in full instead of having its edges cut off ([#507](https://github.com/sfirke/meutch/pull/507)).
- When an item owner moves a loan's due date earlier, the borrower's email now says "Due Date Updated" rather than "Loan Request Approved", which is what it said before. Loan emails also no longer pick their subject line out of wording the sender typed themselves, so an owner's own note can no longer be mistaken for a different kind of loan event ([#485](https://github.com/sfirke/meutch/pull/485)).
- The app now recognizes the address of the person making a request, rather than seeing every visitor as the load balancer sitting in front of it. Rate limits on the mobile API are counted per client again — previously every caller shared one budget, so one busy app could use up the allowance for everyone — and the address recorded in the server logs is the one the load balancer vouches for instead of one a caller could make up ([#481](https://github.com/sfirke/meutch/pull/481)).
- The "View Item Details" button in loan reminder emails (due soon, due today, and overdue) is now a "View Loan" button that takes you to the message thread for that loan, where you can see its status and reply to the other person, instead of to the item page which does not show the loan at all ([#479](https://github.com/sfirke/meutch/pull/479)).
- Removed the "Withdraw interest" button from giveaway pages, along with the "You've expressed interest!" banner that went with it. Interest in a giveaway is now recorded when you message the owner, so withdrawing did not actually take you out of the running — the owner could still pick you straight from your message thread, and sending one more message put you back in the pool. Worse, on a "Circles only" giveaway it could cost you access to the item page. If you no longer want an item, just say so in your message thread with the owner ([#477](https://github.com/sfirke/meutch/pull/477)).
- The person assigned to receive a giveaways now sees that that status on the item's page. Previously even the selected recipient was told there "This giveaway is pending pickup by another user" ([#475](https://github.com/sfirke/meutch/pull/475)).

### API development (continued)
- Cut the query cost of circle, request, and feed reads across the app and the API ([#480](https://github.com/sfirke/meutch/pull/480)).
- The conversation list in the API now always says whether a conversation is archived. Before, conversations started before the messaging overhaul returned an empty value there instead of "not archived" ([#513](https://github.com/sfirke/meutch/pull/513)).
- Removed the `GET /api/v1/requests` list endpoint, the API counterpart of the old requests browse page. `GET /api/v1/feed?types=requests` returns the same requests ([#515](https://github.com/sfirke/meutch/pull/515)).

### Developer Experience
- Application logs now actually reach the logs. Production runs at INFO instead of WARNING and `LOG_LEVEL` can be changed by an environment variable so increasing the detail during an incident doesn't require a code deploy ([#482](https://github.com/sfirke/meutch/pull/482)).
- The site now runs two web workers instead of one, so a single slow request no longer holds up everyone else. Previously one stuck request could make the whole site unreachable until it restarted itself. Each worker's database connections are now capped so that two workers can't use up everything the database allows ([#494](https://github.com/sfirke/meutch/pull/494)).
- Bumped the `ruff` linter to a version that understands Python 3.14, and reformatted the whole codebase with it in one commit that `git blame` skips ([#527](https://github.com/sfirke/meutch/pull/527)).

## August 2026

### Features
**Minor**:
- You can now view the profile of anyone you have a message thread with, even if you share no circles. Circle admins can view profiles of users with a pending request to join a circle they administer (profile link in the join-request notification email also now works) ([#466](https://github.com/sfirke/meutch/pull/466)).

### Bug fixes
- Request bodies are now capped at 128 MB. Previously nothing limited how much data a single request could push into the server, so one request could occupy a worker indefinitely. The 100 MB per-photo limit is unchanged and a normal batch of phone photos is far below the cap, but uploading several unusually large photos at once is now rejected with a page explaining the limit ([#474](https://github.com/sfirke/meutch/pull/474)).
- Giveaways listed as "Circles only" are now actually limited to your circles on the item page itself. Browse, search, and the home feed already respected that setting, but anyone signed in who had the link could open the item page for a circles-only giveaway. People who already expressed interest, and the person selected to receive the item, keep their access even if they later leave the circle you share ([#473](https://github.com/sfirke/meutch/pull/473)).
- Hyperlinked names: names in the home feed are links to user profiles, but no longer are links when you are not able to view a user's profile. Previously, pages such as a public giveaway's item page, a public request's detail page, and the giveaway recipient-selection pages offered a link that only led to "You can only view profiles of users in your circles" ([#466](https://github.com/sfirke/meutch/pull/466)).
- Links are now clickable wherever people write text — message threads and message notification emails, request and item descriptions (home feed, detail pages, and public share pages), circle descriptions, profile bios, and the message attached to a giveaway request — so a URL someone sends you no longer has to be copied and pasted. URLs written without a scheme, like `www.example.com`, are linked too, and long links in the home feed are shortened so they do not crowd out the description. This text is also now properly escaped everywhere it is displayed ([#472](https://github.com/sfirke/meutch/pull/472)).
- Text that people write — names, item and circle names, descriptions, and message bodies — is now escaped in the HTML version of every notification email: digests, new-message and circle join-request notifications, loan reminders, and Contact Us submissions. Previously, HTML typed into one of those fields was rendered as markup in the recipient's email client rather than shown as the characters that were typed ([#447](https://github.com/sfirke/meutch/pull/447)).
- The Contact Us form no longer errors when submitting with the "Other" category ([#470](https://github.com/sfirke/meutch/pull/470)).
- Circle join requests now show the requester's name on mobile portrait layouts — previously the name collapsed out of view, leaving only the avatar and action buttons ([#465](https://github.com/sfirke/meutch/pull/465)).
- The page shown when a giveaway is no longer available offered both a "Browse Giveaways" button and a "Back to Home" button, which went to the same place. Only "Back to Home" remains ([#478](https://github.com/sfirke/meutch/pull/478)).

### Developer Experience
- Removed the leftover code for the standalone Giveaways and Requests browse pages, which the home feed replaced. Their templates and styles were still in the repository despite never being rendered, the two URLs were empty redirects to the home page, and the home page view was still assembling a dozen unused variables from its browse-page days. The `/giveaways` and `/requests/` URLs now return a Not Found page rather than redirecting ([#478](https://github.com/sfirke/meutch/pull/478)).

## July 2026

### Features
**Major**:
- Refactor messages infrastructure to create conversations, enabling archiving of messages and an overhaul of the inbox with pagination, sorting, and bulk actions to mark-read and archive:
  - Revised database schema in ([#436](https://github.com/sfirke/meutch/pull/436))
  - New inbox backend functionality in ([#438](https://github.com/sfirke/meutch/pull/438)).
  - Frontend changes to finish the work in ([#439](https://github.com/sfirke/meutch/pull/439)).

**Minor**:
- Registration now shows contextual guidance when a user signs up with an already-registered email — unconfirmed users are prompted to resend the confirmation link, and confirmed users are directed to the forgot-password flow ([#456](https://github.com/sfirke/meutch/pull/456)).
- Message notification emails can now be replied to by email; Mailgun inbound replies create normal conversation replies in Meutch ([#449](https://github.com/sfirke/meutch/issues/449)).
- Added a Contact Us form so authenticated users can message the Meutch team directly from the app, replacing the external GitHub Issues link in the footer ([#448](https://github.com/sfirke/meutch/pull/448)).
- Improved the giveaway request and handoff experience - no more needing to click "I want this!", instead owners can choose from anyone who messages. Also allows for marking giveaways handed off outside of Meutch ([#445](https://github.com/sfirke/meutch/pull/445)).
- On the View Circle page, show the members 20/page instead of all at once ([#433](https://github.com/sfirke/meutch/pull/433)).
- Community Activity now hides claimed giveaways by default and includes a filter to show them when desired ([#424](https://github.com/sfirke/meutch/issues/424)).
- Claimed giveaway cards in the home feed are now visually distinct — dimmed with a gray border and reduced opacity — making it clear at a glance which giveaways are no longer available ([#455](https://github.com/sfirke/meutch/pull/455)).

### Developer Experience
- Remove legacy `item`/`request`/`circle` kwargs from `MessageFactory`; all test call sites now use `conversation=` directly via `ConversationFactory` ([#437](https://github.com/sfirke/meutch/pull/437)).
- Get dev data seeding working again, it broke in #436 ([#450](https://github.com/sfirke/meutch/pull/450)).

### Bug fixes
- Hide "View Item" link for claimed giveaway events in the home feed - clicking it previously led to a page stating the item was already claimed ([#453](https://github.com/sfirke/meutch/pull/453)).
- Streamlined email digest fulfilled/claimed rendering: unified phrasing across both resolution variants, replaced green status pills with a subtle gray "New" label for items the user hasn't seen before, kept descriptions only for first-time items, and grouped new-resolved entries before previously-seen resolutions ([#427](https://github.com/sfirke/meutch/pull/427)).
- Improve formatting of buttons, especially on mobile, for the circle admin interface as well as site admin and item detail card ([#434](https://github.com/sfirke/meutch/pull/434)).

## June 2026

### Features
**Minor**:
- Added a Privacy Policy and Terms & Conditions, linked from the site footer ([#421](https://github.com/sfirke/meutch/pull/421)).
- Make it the default to view one's own activity in feed, add a toggle to disable if desired ([#414](https://github.com/sfirke/meutch/pull/414)).
- New members who have not joined any circles yet are now redirected into circle discovery after login, with a stronger onboarding prompt and personalized recommendations that preview what each suggested circle would unlock ([#395](https://github.com/sfirke/meutch/pull/395)).
- Introduced "regional" circles that are stand-ins for e.g., a Craigslist region. Admins promote these circles to official regional status, at which point they get pinned at the top of zero-circle onboarding recommendations ([#400](https://github.com/sfirke/meutch/pull/400)).
- Improve workflow for marking a request fulfilled, showing the button in every location where the user might want to take that action ([#431](https://github.com/sfirke/meutch/pull/431)).

### Bug fixes
- Claimed giveaways no longer show a "Borrowed" status badge in the conversation "Item Status" card — they now correctly display "Rehomed" ([#398](https://github.com/sfirke/meutch/pull/398)).
- Can no longer edit a fulfilled giveaway ([#406](https://github.com/sfirke/meutch/pull/406)).
- Clicking "View Loan" on My Activity page now takes you to the current loan, not the first time the item was loaned (affected both borrowers and lenders) ([#410](https://github.com/sfirke/meutch/pull/410)).

### API development (continued)
- Add API loan activity reads and loan actions, including active borrowing/lending views plus loan request, approve/deny, cancel, complete, and extend endpoints ([#393](https://github.com/sfirke/meutch/pull/393)).
- Add API giveaway-interest reads and giveaway actions, including owner-side interest management, express/withdraw interest, recipient select/change, release-to-all, and confirm-handoff endpoints([#405](https://github.com/sfirke/meutch/pull/405)).
- Harden the API for production with request-level throttles on auth and write endpoints, rollout controls for full-disable and read-only modes, request-id correlation headers, JSON `429`/`500` handling, and deployment guidance for shared limiter storage. ([#407](https://github.com/sfirke/meutch/pull/407)).
- Harden the API further: progressive account lockout after repeated failed logins (15 minutes, doubling per successive lockout up to an hour), a password minimum of 8 characters applied consistently to the web forms and the API, per-user rate limits on read endpoints, a 1 MB ceiling on non-upload API request bodies with `413` responses, `X-API-Version` and security response headers, and a `flask api cleanup-expired-tokens` CLI command for token blocklist maintenance ([#426](https://github.com/sfirke/meutch/pull/426)).

## May 2026

### Features

**Minor**:
- Profiles, loan-request conversations, and giveaway requester views now show the circles you have in common with the other user, with linked circle badges for quick context and an explicit empty state when a giveaway requester shares no circles with you ([#345](https://github.com/sfirke/meutch/pull/345)).
- Digest emails now surface fulfilled requests and claimed giveaways, including clear labels when an item is both created and resolved within the same digest window ([#339](https://github.com/sfirke/meutch/pull/339)).
- Admin panel now separates user management from analytics, with a new Monthly Active Users chart that tracks qualifying activity from January 2026 onward ([#342](https://github.com/sfirke/meutch/pull/342)).
- Address entry forms now use Canada-friendly "State/Province" and "Postal Code" wording, plus country dropdowns that put the United States of America and Canada first while keeping the existing geocoding flow ([#362](https://github.com/sfirke/meutch/pull/362)).
- Registration now lands on a clearer email-confirmation guidance page that explains the next step, keeps resend as a secondary action until it is needed, routes unconfirmed logins back into the same flow, and offers a start-over path for mistyped email addresses ([#390](https://github.com/sfirke/meutch/pull/390)).

### Bug fixes
- Geocoding now sends structured address components to Nominatim and retries without the postal code when that field blocks an otherwise valid street-level match ([#362](https://github.com/sfirke/meutch/pull/362)).
- Public giveaways from user without circles now appear in home feed and digest, consistent with how requests are treated ([#369](https://github.com/sfirke/meutch/pull/369)).
- Fixes to block block dual-item creation: adopt idempotency token, disable form submission button ([#377](https://github.com/sfirke/meutch/pull/377)).
- Delete item modal is no longer grayed out and untouchable when deleting an item from profile page (fixes #376) ([#377](https://github.com/sfirke/meutch/pull/377)).


### Developer Experience
- Massive refactor that split `routes.py` into many views and pushed the app logic down into a new service layer ([#352](https://github.com/sfirke/meutch/pull/352)).
- Align local pre-push linting with CI by sharing the same branch-diff `pre-commit` runner and documenting the diff-scoped command ([#339](https://github.com/sfirke/meutch/pull/339)).

### API development
- Add initial `app/api/v1` scaffolding, bootstrap JSON endpoints, and an API design document to prepare for a mobile client ([#354](https://github.com/sfirke/meutch/pull/354)).
- Extract auth, profile, location, and account-setting workflows into reusable services so the web layer and upcoming API can share the same business logic ([#355](https://github.com/sfirke/meutch/pull/355)).
- Extract shared read-side query helpers for item discovery, messaging inboxes/threads, request visibility, and circle browse/detail views so future API endpoints can reuse the web app's visibility and pagination rules ([#358](https://github.com/sfirke/meutch/pull/358)).
- Extract shared write-side logic into service layer ([#360](https://github.com/sfirke/meutch/pull/360)).
- Add the first reusable API foundation layer: structured JSON error handling, shared pagination helpers, and Marshmallow boundary schemas for upcoming read endpoints ([#361](https://github.com/sfirke/meutch/pull/361)).
- Add JWT-backed `/api/v1/auth` endpoints with access/refresh tokens, refresh rotation and revocation, current-user identity, and mobile-facing register/reset workflows ([#363](https://github.com/sfirke/meutch/pull/363)).
- Add read-only API endpoints with some minor related refactoring ([#370](https://github.com/sfirke/meutch/pull/370)).
- Add foundation for API writes ([#374](https://github.com/sfirke/meutch/pull/374)).
- Add API mutation parity for user profile/settings/location/acct deletion ([#382](https://github.com/sfirke/meutch/pull/382)).
- Add API mutation parity for requests/messages ([#384](https://github.com/sfirke/meutch/pull/384)).
- Add API mutation parity for circles, including create/edit flows, join-request actions, leave/delete behavior, and admin/member management ([#385](https://github.com/sfirke/meutch/pull/385)).
- Add API mutation parity for items, including item create/edit/delete flows, image upload/reorder/delete endpoints, and shared giveaway-versus-loan invariant enforcement ([#391](https://github.com/sfirke/meutch/pull/391)).

## Apr 2026

### Features

**Major**
- Allow users to upload up to eight images per item listed, with associated enhancements ([#316](https://github.com/sfirke/meutch/pull/316)).

**Minor**
- `share/` pages get the aesthetic and the "how/why" content from the main landing page ([#323](https://github.com/sfirke/meutch/pull/323)).
- Surface giveaway actions in the owner-recipient conversation, both for recipient assignment and handoff confirmation. Also add item deletion modal that stops pending-pickup items and active loans from being deleted ([#329](https://github.com/sfirke/meutch/pull/329)).

### Bug fixes
- Items can no longer be converted to giveaways while they still have pending or approved loan requests ([#334](https://github.com/sfirke/meutch/pull/334)).
- Giveaways can no longer be converted back into loan items once people have expressed interest, pickup is pending, or the handoff is complete ([#335](https://github.com/sfirke/meutch/pull/335)).
- Fix section stretch on request giveaway screen ([#336](https://github.com/sfirke/meutch/pull/336)).
- Hide loan extension button from pending loan, improve redirect after extending loan ([#337](https://github.com/sfirke/meutch/pull/337)).


### Developer Experience
- Seeded loan data now includes messages, `./dev-start seed` can run when alembic table is missing/hasn't been initialized yet ([#307](https://github.com/sfirke/meutch/pull/307)).
- Add shared `pre-commit` linting with `ruff` and `pylint --errors-only`, plus GitHub PR enforcement for the same hooks ([#338](https://github.com/sfirke/meutch/pull/338)).

## Mar 2026

### Features

**Major**
- Implement an activity feed for the home page, replacing Giveaways and Requests dedicated pages ([#259](https://github.com/sfirke/meutch/pull/259)).
- Overhaul user's view of own profile ([#228](https://github.com/sfirke/meutch/pull/228)).
- Improve search capabilities and combine search into the home page (now "Find") ([#251](https://github.com/sfirke/meutch/pull/251)).
- Add configurable email digest system (daily/weekly/none), including signup/profile/admin controls, digest content based on feed activity, and shared daily scheduler integration with loan reminder job ([#280](https://github.com/sfirke/meutch/pull/280)).
- Add owner-generated 30-day share links for regular items, including anonymous preview pages and token-backed borrow requests for recipients outside the owner's circles ([#294](https://github.com/sfirke/meutch/pull/294)).
- Convert unauthenticated landing page to a modern vertical long-scrolling page ([#298](https://github.com/sfirke/meutch/pull/298)).

**Minor**
- Hide pending-pickup claimed giveaways from view of users other than owner and recipient, create item-unavailable page, improve formatting of rehomed item ([#215](https://github.com/sfirke/meutch/pull/215)).
- Add search bar for own items ([#252](https://github.com/sfirke/meutch/pull/252)).
- Requests feed now defaults to an "All" view that combines public requests and shared-circle requests, keeps a "My Circles" filter, and defaults new requests to public visibility ([#255](https://github.com/sfirke/meutch/pull/255)).
- Make all text adjacent to a radio button or checkbox tappable ([#263](https://github.com/sfirke/meutch/pull/263)).
- Improve conversation view about an item (image formatting, say "pending pickup" instead of "borrowed") ([#264](https://github.com/sfirke/meutch/pull/264)).
- Fix unread message badge alignment on mobile and desktop for clarity ([#265](https://github.com/sfirke/meutch/pull/265)).
- DRY the new-user no-circle empty state across Home and Find, remove duplicate join-circle prompt on Find, and improve Circle discovery UX (default 25-mile filter, membership-first ordering after distance filter, private circles included in browse results, unlisted search moved lower, and member facepiles on circle results) ([#268](https://github.com/sfirke/meutch/pull/268)).
- Refactor circles to use `circle_type` (`open`/`closed`/`secret`) as the single behavior source, replacing legacy visibility labels (`public`/`private`/`unlisted`) ([#271](https://github.com/sfirke/meutch/pull/271)).
- Show distance (if available) to giveaways and requests on activity feed ([#275](https://github.com/sfirke/meutch/pull/275)).
- Add button to sort items on Find page by distance or date created ([#276](https://github.com/sfirke/meutch/pull/276)).
- Increase prominence of "Create" floating action button on mobile ([#296](https://github.com/sfirke/meutch/pull/296)).
- Show distances in buckets, e.g., "2-5 mi" instead of "2.4 mi" to improve user privacy ([#302](https://github.com/sfirke/meutch/pull/302)).
- Make loan activity easier to find: add "View Loan" button to item cards and item detail page, restructure My Activity tab to combine item thumbnail and name into one clear link with a dedicated "View Loan" action button that links to the conversation ([#304](https://github.com/sfirke/meutch/pull/304)).

### Bug Fixes
- Fix: submitting a borrow request without a message now correctly shows an inline validation error instead of silently doing nothing on mobile browsers ([#213](https://github.com/sfirke/meutch/pull/213)).
- Fix: users without location set now can't create public giveaways or requests ([#231](https://github.com/sfirke/meutch/pull/231)).
- Fix: pending private-circle join approvals no longer count as unread messages; circles pending badge remains the admin signal, and already-handled join requests can no longer be re-processed by another admin ([#257](https://github.com/sfirke/meutch/pull/257)).
- Fix: hide members of a closed circle from being viewable in search results ([#273](https://github.com/sfirke/meutch/pull/273)).
- Fix: consolidate digest display/change UI in the admin panel to eliminate scrollbar ([#291](https://github.com/sfirke/meutch/pull/291)).
- Fix: if no unread messages in conversation, retain focus on action buttons instead of scrolling to bottom ([#141](https://github.com/sfirke/meutch/pull/141)).
- Fix: improve formatting of image and banner in giveaay item details ([#300](https://github.com/sfirke/meutch/pull/300)).
- Fix XSS in list-item flash message ([#303](https://github.com/sfirke/meutch/pull/303)).

### Developer Experience
- Add hash-based cache-busting for CSS and JS static files so browsers always load the latest styles and scripts after a deploy ([#230](https://github.com/sfirke/meutch/pull/230)).

## Feb 2026

### Features

**Major**
- Implement user requests ([#192](https://github.com/sfirke/meutch/pull/192))
- Add "vacation mode" toggle to user profile ([#147](https://github.com/sfirke/meutch/pull/147)). When enabled, it hides user's items from being discovered (existing loans persist).
- Photo processing improvements: rotate, crop, zoom for uploaded photos; shared `notifications.js` for re-usable toast behavior ([#164](https://github.com/sfirke/meutch/pull/164)).
- Add shareable links for public giveaways, requests, and circles (both public and private) with rich link previews for social media and SMS, including entity images and metadata. ([#196](https://github.com/sfirke/meutch/pull/196)).

**Minor**
- Show the full image for an item (letterboxing as needed) by changing CSS attributes. Images are no longer arbitrarily cropped ([#171](https://github.com/sfirke/meutch/pull/171))
- Add Open Graph and Twitter Card meta tags for link preview support ([#144](https://github.com/sfirke/meutch/pull/144)) — Link previews now include title, description, and image for better sharing on social and SMS.
- Add drag & drop support for image uploads ([#143](https://github.com/sfirke/meutch/pull/143)) — Desktop users can drag images onto upload fields; accessibility and validation included.
- Add mobile keyboard auto-capitalization for item title fields ([#163](https://github.com/sfirke/meutch/pull/163)).
- Add opt-in "Remember this device for 30 days" at login with explicit secure cookie/session policy defaults for better sign-in persistence.

### Fixes
- The admin panel no longer freezes on page load - there had been an infinite JavaScript loop ([#170](https://github.com/sfirke/meutch/pull/170))
- Speed up creation of seed data by caching hashed passwords ([#167](https://github.com/sfirke/meutch/pull/167)).
- Edit item form submit button now says "Save" instead of "List Item" for better clarity on the edit action.
- Making a claim request on a giveaway now triggers a email message and in-app notification to the item owner. Circle join requests + the decision reply messages now appear as in-app messages in addition to emails ([#205](https://github.com/sfirke/meutch/pull/205)).
- Item detail images now keep their full height on mobile instead of being constrained to a cropped-looking 300px frame([#221](https://github.com/sfirke/meutch/pull/221)).
- Add a custom 404 page ([#218](https://github.com/sfirke/meutch/pull/218)) and CSRFError handler([#220](https://github.com/sfirke/meutch/pull/220)).
- No longer include original filename on images ([#219](https://github.com/sfirke/meutch/pull/219)).
- After registration, users are redirected to the email-confirmation guidance page instead of the login page (since unconfirmed accounts cannot sign in yet). A `?next=` URL present at registration is saved and restored after email confirmation, so users who follow a share link and register are returned to that page once they log in.([#232](https://github.com/sfirke/meutch/pull/232), [#240](https://github.com/sfirke/meutch/pull/240)).
- Make giveaway cards easier to distinguish from loans by using a diagonal FREE ribbon in feed/search item cards ([#223](https://github.com/sfirke/meutch/pull/223)).

### Developer Experience
- Add manual testing overrides for scheduled email job (`flask check-loan-reminders`) so developers can repeatedly test digest and loan reminder email flows without waiting for natural cadence windows.
- Create separate dev (sample data) vs. test databases so they stop stepping on each others' toes ([#206](https://github.com/sfirke/meutch/pull/206)).

## Jan 2026

- Giveaways feature (grouped work across multiple PRs): core features and recipient selection, UI & timezone handling, notification emails, and homepage showcasing ([#124](https://github.com/sfirke/meutch/pull/124), [#126](https://github.com/sfirke/meutch/pull/126), [#135](https://github.com/sfirke/meutch/pull/135), [#138](https://github.com/sfirke/meutch/pull/138), [#139](https://github.com/sfirke/meutch/pull/139)) — Full giveaway workflow, recipient management, timezone handling, and homepage display of public giveaways.
- Footer navigation improvements: better wording and links ("How it Works") ([#152](https://github.com/sfirke/meutch/pull/152)).
- Add PR size labeler GitHub Action to help reviewers quickly see PR size ([#153](https://github.com/sfirke/meutch/pull/153)).
- Speed up tests via session-scoped fixtures and cleanup improvements ([#134](https://github.com/sfirke/meutch/pull/134)).
- Remove deprecated `search_circles` route ([#131](https://github.com/sfirke/meutch/pull/131)).
- Fix: users should not be able to browse another user's item list from their profile ([#133](https://github.com/sfirke/meutch/pull/133)).
- Fix: category field retained when editing items ([#130](https://github.com/sfirke/meutch/pull/130)).
- Fix URL in `README.md` ([#122](https://github.com/sfirke/meutch/pull/122)).
