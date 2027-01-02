# User safety: reporting, blocking and moderation

Design for [issue #183](https://github.com/sfirke/meutch/issues/183). Approved by Sam 2027-01-01. Reporting and the admin Reports page are in review (#671, #672, #673).

"Decided" means Sam chose it in conversation. "Proposed" means it was filled in while writing; Sam approved the doc with these in it.

## Why

Meutch has had no bad actors so far, but the mobile app can't go into the App Store or Google Play without these tools. The aim is to meet both stores' rules, keep people safe using ordinary, well-understood patterns, and leave a base to extend. Meutch is a small community with a few volunteer admins, so the workload for reviewers and admins has to stay small.

### What the stores ask for

Apple guideline 1.2 and Google Play's User Generated Content policy, read 2027-01-01:

| Requirement | Store | Covered by |
|---|---|---|
| Report content and people in the app | Both | Reports |
| Block people | Both | Blocks |
| Act on reports in a timely way (neither gives a number of hours) | Both | Admin email, Reports page, removal, suspension |
| Accept the terms before posting | Google | Terms acceptance |
| Define and prohibit objectionable content in the terms | Google | Terms sections 5 and 6, with small additions |
| Filter objectionable material before it is posted | Apple | Word filter |
| Published contact information | Apple | `hello@meutch.com` on the terms page. Not met today: the contact page needs sign-in and the terms give no address |

## Goals

- A member can report or block from the place where the problem is, on web and mobile.
- Admins hear about a report right away and can act on it from one page.
- Every moderation decision leaves a record.
- Pull requests split at natural seams, tests included: about 1,000 changed lines at most, and never over 1,500.

## Non-goals for now

Mute, a separate mod group, reports handled by circle admins, appeals, strikes, automatic hiding, photo scanning, scanning private messages, removing single private messages, a public transparency report, and telling a reporter the outcome.

## What would make this a failure

- Reports become a way to silence someone: reported content must stay up until an admin decides.
- Meutch tells someone they were blocked, or who reported them.
- A block strands a borrowed item.
- Blocking works on the home page but leaks through search, digests or the API.

## Behavior

### Reporting

- Decided: members can report a post (item or request), a message, a circle or a person. Content stays up until reviewed. All admins are emailed. The report keeps a copy of what was reported. An admin can't handle a report about themselves.
- Proposed: a reason is required (harassment or hate, sexual content, prohibited item, scam or misrepresentation, spam, something else), with optional details.
- Proposed: you can only report something you can see. Each member can have one open report per target, and reporting is rate limited with the existing limiter.
- Proposed: reporting a message shares it with admins along with up to five messages either side. The form says so.
- Proposed: the copy holds text and photo links, not photo files. If the author deletes the post, its photos may be gone.
- Proposed: the admin who is the subject of a report isn't emailed about it, and doesn't see it on the Reports page.
- Proposed: a report about a circle has no reported person, so any admin can handle it.
- Proposed: reports are kept for one year after they are resolved.

### Reports page and admin actions

- Decided: a Reports page, post removal, and suspending and restoring accounts.
- The page is its own admin tab, open reports first. Resolving records the outcome, an optional note, who and when.
- It uses its own permission check, `can_moderate`, which today means `is_admin`. A mod group later adds a flag and changes that one check.
- Proposed: removing a post is permanent and uses the existing deletion code. Existing limits apply: an item on an active loan or in a handoff can't be removed until that ends, and a completed giveaway can't be removed, though only its two parties can see it. Deleting an item also deletes its conversations, as it does when the owner deletes it, so the report's copy is what remains. A removed request is only marked deleted and its text stays in the database.
- Proposed: site admins may edit a circle's name, description and photo, since circles have no removal tool.
- Proposed: the author is emailed when a post is removed or an account is suspended, with the reason an admin writes, and never who reported it.
- Removals, suspensions and restores are written to `AdminAction`, which is permanent.

### Suspension

- A suspended member can't sign in, and existing web and app sessions stop working. Nothing is deleted.
- Their posts and profile are hidden from everyone except site admins and the admins of their circles.
- Conversations with them become read-only with the neutral notice, except as needed to finish an active loan or handoff. The other person may still write there, and loan actions still work for them.
- Proposed: suspending cancels pending loan requests and giveaway interest in both directions, silently, as a block does.
- Proposed: only an owner can close a loan or handoff, so a suspended owner would leave it open forever. Admins get an action to close it.
- Proposed: if the member is the only admin of a circle, the longest-standing other member becomes an admin, as when someone leaves. Restoring the account doesn't undo that.

### Blocking

Decided, unless marked:

- Each person's posts, items and profile disappear for the other everywhere, including digest emails. Nobody is notified.
- Pending loan requests and giveaway interest between them are canceled. Proposed: this is silent, with no message or email to either person.
- An active (approved) loan or agreed (pending pickup) giveaway handoff continues. That item and its conversation stay open to both until it ends.
- Conversations:

| | Person who blocked | Person who was blocked |
|---|---|---|
| Where it is | Moved to their archive | Unchanged |
| Reply box | "You blocked this member," with an unblock link | "This member isn't available, so you can't reply." |
| Blocked icon | By the person's name and messages | Never shown |

- A conversation kept open by a loan or handoff is archived for the person who blocked when that ends.
- Replying to an old notification email follows the same rules as replying on the site.
- The notice for deleted and suspended accounts is the same one a blocked person sees.
- Circle admins and members still see each other in the member list and join requests. Proposed: in the list this is name and photo only, with no link to the profile.
- Each person's member count matches the members they can see. The "last member" check uses the true count.
- Unblocking is available from a Blocked members list in settings. Conversations stay archived until moved back or a new message arrives. Canceled requests stay canceled.
- The block screen says "We won't tell them, but they may notice," and offers to report the person too.
- Proposed: a site admin's ordinary pages respect blocks like anyone else's. Their admin pages and access to any profile don't.
- Logged-out share previews can't respect blocks, because we don't know who is looking.

### Word filter

- Decided: a short list of slurs and explicit terms refuses the post with a request to reword. It covers items, requests, circles and profiles, not private messages. Refusals are logged and flagged to admins.
- Matching ignores case and matches whole words only. Names at sign-up are checked too (proposed).
- Each refusal is an activity log event with the field, the matched word and an excerpt of up to 200 characters. Admins get at most one email per member per day.
- The list lives in the code, so changing it is an ordinary pull request.

### Accepting the terms

- Decided: required at sign-up, and once for existing members.
- Proposed: the sign-up checkbox becomes "I am at least 13 years old and agree to the Terms and conditions."
- Proposed: existing members see a one-time page on their next visit. Until they accept they can still reach the terms, privacy policy, contact page, sign out and account deletion.
- In the API, anything that changes data returns a `TERMS_NOT_ACCEPTED` error until accepted, with the same exceptions. The mobile app is still in development, so breaking current builds is fine (decided), and API sign-up requires acceptance too.
- The terms gain a plain statement that abusive content and members are not tolerated, and how to report them. The privacy policy gains reports, blocks and refused posts.
- Later edits to the terms don't ask everyone again.

## Approaches considered

Blocking was the real choice:

- **A. One shared rule applied in each place (chosen).** A helper answers "who is hidden from this viewer?" and each query uses it, much as vacation mode works now. A new page could forget it, so a test blocks someone and checks that they are gone from each main page and API list.
- **B. An automatic filter on every database query.** Covers new pages for free, but it is hidden behavior that needs exceptions for admins, loans and old conversations, and direct member-table lookups would bypass it.
- **C. Treat a block as no longer sharing a circle.** Least code, but public giveaways and requests would still show.

## How it fits the code

- `reports`: reporter, target type and id (the pattern `ActivityLog` uses), reported user, reason, details, JSON copy, status, outcome, note, resolver, timestamps.
- `user_blocks`: blocker, blocked, created date, unique per pair.
- `users`: `suspended_at`, `terms_accepted_at`.
- One helper module supplies the hidden-member rule (blocked in either direction, or suspended) as a query filter for lists and a check for single records.
- Single-record checks go in `build_item_access_state`, `can_view_request` and `profile_access_reason` with its batched version. The loan request route has a separate check, `_shares_circle_or_has_item_token_access`, that needs it too. Share tokens don't override a block.
- List filters go in `item_queries`, `home_feed`, `giveaway_visibility` and `circle_queries`.
- The message rule goes in `message_service`, which the site, the API and email replies all use. `Conversation.can_reply` has to become specific to the viewer.
- The word filter goes in the item, request, circle, profile and sign-up services, so web and API share it.
- New activity events cover report created and resolved, block added and removed, and post refused.

### Activity log pruning

`ACTIVITY_LOG_RETENTION_DAYS` is 90 and the privacy policy promises deletion, but no command deletes anything. This project puts members' refused text in the log, so the prune command comes first and later clears old reports as well.

## Pull requests

Split where a change stands on its own. Estimates include tests.

| # | Change | Estimate |
|---|---|---|
| 1 | Command to prune the activity log | 120 |
| 2 | Reporting: posts, messages, circles and people, on the web and in the API, with the email to admins | 1,000 |
| 3 | Reports page: resolve a report, remove a post, edit a circle | 750 |
| 4 | Suspend and restore accounts, and close loans or handoffs they leave open | 650 |
| 5 | "Isn't available" notice in conversations with deleted and suspended accounts, web and API | 250 |
| 6 | Blocks, part 1: the table and shared rule, applied to posts, profiles, lists, digests and member counts | 1,100 |
| 7 | Blocks, part 2: conversations, pending requests, the block button, settings list and API | 850 |
| 8 | Word filter, log event and admin email | 400 |
| 9 | Accept terms: web page, sign-up, the API check, and terms, privacy and contact text | 450 |

6 and 7 are stacked and released together. 1, 8 and 9 don't depend on the rest. The mobile app then needs three: reporting, blocking, and terms.

## Before release

- Sam sets up `hello@meutch.com`. It has to receive mail before 9 goes live.
- The prune command has to be scheduled in production after 1 is merged.

## Left to the builder

Names of routes, forms and fields; exact wording beyond the quoted text; page layout within `STYLE_GUIDE.md`; the contents of the first word list, which Sam reviews in its pull request; and index choices.
