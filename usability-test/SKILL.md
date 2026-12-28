---
name: usability-test
description: >-
  Writes a usability test for a feature, workflow, or task. Given a whole
  experience such as checkout, it learns the real flow and groups tasks
  into one table per feature area, with columns Goal, Task, Start, Done
  when, and Final Result (De-risked, Minor Risk, or Major Risk). It also
  writes one participant sheet with Task, Notes, TTC (time to complete),
  and Result (Clean, Difficult, or Blocked), and flags missing flows with
  the goal and task you would run if they existed. Use when the user asks
  to create a usability test, write a test plan, or define task scenarios
  for a feature, workflow, or task.
---

# Usability test

Produce the test as tables. Do not explain the method, choose a sample size, or write a discussion guide or a satisfaction survey.

A feature name is enough ("our checkout experience"). Learn that feature, then write the test. Do not ask the user to list the steps. If nothing is named, ask what a person should be able to do, then stop. If two different flows share the name, ask which one.

## Learn the feature

Do this before writing any Goal or Task.

**The product is in the workspace, or a running app is reachable.** Walk it the way a person would.

1. Find where the experience starts and where the person knows it is finished. Search routes, screens, and navigation for the words they used.
2. Move forward screen by screen. On each screen, note the actions that change the outcome: add, remove, change, continue, submit, and the state that confirms success.
3. Prefer a running UI over what the code merely implies. Use the product's nouns.
4. Scored tasks are capabilities you found in the product.
5. On each screen, look for the ordinary way to go back, keep doing what they were doing, undo, or tell that it worked. If a person already in this experience needs that move and the product does not offer it, set it aside as a missing flow. The browser's Back button is not the product offering it.

A checkout that bills later has no card step. That is the product, not a gap. Do not invent a payment task, and do not call the missing card step a missing flow.

**The product is not available.** Say so in the Source line. Decompose the experience at the grain of the checkout example below. Mark the test Assumed. Do not list missing flows. You can only call a flow missing after you have looked.

## What becomes a task

One capability per row. A capability is one thing a person thinks they are doing, not one form field and not the whole feature. "Enter card information" is one row. "Enter the CVC" is not. "Complete checkout" is not.

Walk in life order and keep a capability when failing it means the experience failed:

1. **Getting something in**, when the experience is impossible without it. Checkout includes adding a product to the cart.
2. **Reaching it** from where a person actually starts.
3. **Checking before committing** — reviewing the items, the total, the destination.
4. **Providing what the commit step requires** — card, address, name. Group fields that are one act.
5. **Knowing it worked.** Confirmation is its own row when the person has to be able to tell.
6. **One normal correction** the product actually offers and people use in ordinary sessions: remove, edit quantity, change address, undo. Not every menu item, and not rare failures (expired card, sold out) unless they asked to test those.

Skip implementation (validation, APIs, webhooks), admin, and analytics. Do not split two wordings of the same end state.

Each task stands alone. Set its Start so a failure on an earlier task does not automatically fail the later ones. Someone who never adds the shoes still gets a fair attempt at removing them, because the moderator puts the shoes in the cart first.

Group rows into main feature areas: a place the person would name, such as Cart, Checkout, or Payment. One table per area. A single task is one area with one row.

## Missing flows

A missing flow is a row you would have written, then looked for, and could not find. It is a note to the builder. It is not a session and it is not on the participant sheet.

Flag it when all of these are true:

- The person is already inside this experience.
- The move is ordinary: go back, leave without losing work, undo the last action, keep shopping or editing, or tell that it worked.
- The screen's only next step is the primary action, or there is no next step.
- You looked, and the product does not offer it.

Do not flag a feature this product is not, a rare failure, or a neighboring idea (a wishlist, a second payment brand) unless this path dead-ends without it.

A cart whose only next step is checkout is the grain of a missing flow: there is no way to continue shopping.

One row in the missing-flows table: what is absent, the Goal, and the Task you would read if it existed. The Task follows the same writing rules as a scored task. No Start, Done when, or Final Result. Do not design the fix, and do not name the control they should add.

If you walked the product and nothing qualifies, one line: **Missing flows:** none on this path.

## Outcome scale

Write this once for the whole test. Do not repeat it on a row, in a cell, or per area.

Copy these three sentences exactly. Do not rename an outcome, round a number, or add a fourth. **Final Result** is one of these, for a task across participants:

- **De-risked.** More than 80% of users completed the task with no issues.
- **Minor Risk.** 50-80% of users completed the task but with some difficulty.
- **Major Risk.** Blocker, <50% completed the task.

**Result** is one word for one person on one task. Do not number the words, and do not average them.

- **Clean.** They reached the end state with no help, no wrong path, and no recovery. This is "completed with no issues."
- **Difficult.** They reached the end state, and at least one of these happened: a stall, a backtrack, an error they recovered from, a question, or a hint.
- **Blocked.** They did not reach the end state, or the moderator finished the task.

"Completed" means Clean or Difficult. They reached the end state.

Fill **Final Result** from the participant sheets, in this order:

1. Under 50% reached the end state → **Major Risk.** 50% is not Major Risk.
2. More than 80% were Clean → **De-risked.** 80% Clean is not De-risked.
3. Anything else → **Minor Risk.** This includes a high completion rate where people struggled. If that pattern is outside "50-80% … with some difficulty," say which part does not match. Do not invent a new outcome.

With fewer than 8 people, still apply the rules, and put the count in Final Result ("4 of 5 clean — Minor Risk"). That band labels these sessions. It is not a stable rate. Notes and TTC do not move the band.

While writing the test, leave every Final Result cell as `—`.

## How to write a row

No line breaks and no vertical bars inside a cell. A Task cell is the full sentence the moderator reads aloud. Every other cell is one sentence.

**Who.** One line for the whole test. Name the people this rate is about, and exclude people who built the product. Use the audience they named. If they named none, write one plausible line. No screener and no quota.

**Goal.** One question for this capability. Name what is uncertain. Do not name a metric or a control.

**Task.** The full sentence the moderator reads aloud, in the second person. Describe what the person is trying to find out or get done, in words they would use. A reason can come first. Keep a specific object when the end state depends on it, such as which shoes. "Buy any shoes you like" cannot be scored.

A task is never a short label, a page title, or an instruction to open a named place. Do not use a button name, a nav label, a section heading, or a menu path. If the task can be finished by matching its words to a label on the screen, rewrite it. A word the person would use for the outcome itself, such as cart, can stay when it names what they came to do.

Bad: Open Me.

Better: Navigate to the page where you would learn more about this person.

"Find the resumé" and "Return to projects" fail the same way when those are labels on the screen. Ask for the outcome: the document they could send someone, or the work they were looking at before. When the product didn't name the object, pick a realistic one.

**Start.** The screen, and what is already true, when the moderator reads the Task.

**Done when.** The end state, checked in the product. Their "yes" is not the result. When the capability is that they can tell, compare what they say to the screen. A match is the end state. A confident wrong answer is Blocked.

**Setup.** Dummy data every participant uses. Put it once, above the tables, never inside a Task.

**TTC (time to complete).** On the participant sheet only. Start when you finish reading the task. Stop at Done when, or when you mark Blocked. Write `m:ss`. A hint does not reset the clock.

**Participant sheet.** One sheet, titled Participant. Say to copy it for each person. Pre-fill Task with the same full sentence as the plan, in the same order. Do not shorten it to a label. Leave Notes, TTC, and Result blank. Result is where they write Clean, Difficult, or Blocked.

## Output

No method preamble. Scale once, then one table per feature area, then missing flows, then one participant sheet, then the pilot line.

```markdown
# [Feature or workflow]

**Source:** [Where you walked this. Or: Assumed. This product isn't available, so strike any capability it doesn't have.]

**Who:** [People this rate is about. Not people who built it.]

**Setup:** [Same dummy data for every participant. Omit the line if there is none.]

## Outcome scale

**Result**, for one person on one task: **Clean** (end state, no help, no wrong path, no recovery), **Difficult** (end state, with a stall, backtrack, recovery, question, or hint), or **Blocked** (end state not reached, or the moderator finished it). Do not average these words.

**Final Result**, for the task across participants:

- **De-risked.** More than 80% of users completed the task with no issues.
- **Minor Risk.** 50-80% of users completed the task but with some difficulty.
- **Major Risk.** Blocker, <50% completed the task.

Under 50% reached the end state → Major Risk. More than 80% Clean → De-risked. Anything else → Minor Risk. 80% Clean is not De-risked. 50% reaching the end state is not Major Risk. With fewer than 8 people, write the count in Final Result ("4 of 5 clean — Minor Risk"). The band labels these sessions. Notes and TTC do not move it.

**TTC** starts when you finish reading the task and stops at Done when, or when you mark Blocked. Write `m:ss`.

## [Feature area]

| Goal | Task | Start | Done when | Final Result |
| --- | --- | --- | --- | --- |
| [One question] | [Full sentence the moderator reads. Outcome, not a label.] | [Screen, and what is already true.] | [End state checked in the product.] | — |

## Missing flows

Not scored. If you walked the product and found none, replace the table with: **Missing flows:** none on this path. If you could not walk the product, omit this section.

| Missing | Goal | Task |
| --- | --- | --- |
| [What you looked for, and the only path the screen offers instead.] | [The question you would test if this existed.] | [Reason. Action. No control names.] |

## Participant

Copy this sheet for each person. Result is Clean, Difficult, or Blocked.

| Task | Notes | TTC (time to complete) | Result |
| --- | --- | --- | --- |
| [The same full task sentence as the plan.] | | | |

Pilot the scored tasks once before scoring anyone.
```

## Example

Input: "Usability test for our checkout experience." The product was walked. One task called "Complete checkout" is wrong. These areas are the grain. Drop a row the real product does not have, and add a capability you found that this list lacks. Do not paste this checkout onto a feature that is not checkout.

```markdown
# Checkout

**Source:** The shop, the cart, checkout, and the payment step.

**Who:** Shoppers who have bought something online in the last year. Not people who built it.

**Setup:** The Nike Airforces. One card that succeeds, used by every participant.

## Outcome scale

**Result**, for one person on one task: **Clean** (end state, no help, no wrong path, no recovery), **Difficult** (end state, with a stall, backtrack, recovery, question, or hint), or **Blocked** (end state not reached, or the moderator finished it). Do not average these words.

**Final Result**, for the task across participants:

- **De-risked.** More than 80% of users completed the task with no issues.
- **Minor Risk.** 50-80% of users completed the task but with some difficulty.
- **Major Risk.** Blocker, <50% completed the task.

Under 50% reached the end state → Major Risk. More than 80% Clean → De-risked. Anything else → Minor Risk. 80% Clean is not De-risked. 50% reaching the end state is not Major Risk. With fewer than 8 people, write the count in Final Result ("4 of 5 clean — Minor Risk"). The band labels these sessions. Notes and TTC do not move it.

**TTC** starts when you finish reading the task and stops at Done when, or when you mark Blocked. Write `m:ss`.

## Cart

| Goal | Task | Start | Done when | Final Result |
| --- | --- | --- | --- | --- |
| Is it clear how to add a product to the cart? | You want the Nike Airforces for a trip on Friday. Add them to your cart. | On the shop. The Nike Airforces are not in the cart. | The Nike Airforces are in the cart. Check the cart. | — |
| Can a shopper remove a product from the cart? | You added the Nike Airforces by mistake. Remove them from your cart. | The Nike Airforces are already in the cart. The shopper is on the shop, not in the cart. | The Nike Airforces are not in the cart. Check the cart. | — |

## Checkout

| Goal | Task | Start | Done when | Final Result |
| --- | --- | --- | --- | --- |
| Is it clear how to get to checkout? | You're ready to buy the Nike Airforces. Take them to checkout. | The Nike Airforces are in the cart. The shopper is not on checkout. | They are on checkout, and the Nike Airforces are there. | — |
| Can a shopper tell what they are about to buy? | You're about to pay. Say what is in your cart and what you will be charged. | At checkout. The cart is the Nike Airforces, total known to the moderator. | What they say matches the items and the total on the screen. | — |

## Payment

| Goal | Task | Start | Done when | Final Result |
| --- | --- | --- | --- | --- |
| Can a shopper enter card information correctly? | You're buying the Nike Airforces. Pay with the card you were given. | On the payment step. They have not paid. | The product accepts the card. | — |
| After checkout, is it clear the payment went through? | You just finished checkout. Show that the payment went through. | Payment was just submitted with the setup card. | The product shows the payment succeeded, and they recognize that. | — |

## Missing flows

| Missing | Goal | Task |
| --- | --- | --- |
| The cart has no way to continue shopping. Checkout is the only next step. | Is it clear how to keep shopping from the cart? | You aren't ready to check out. From your cart, go back to shopping. |

## Participant

Copy this sheet for each person. Result is Clean, Difficult, or Blocked.

| Task | Notes | TTC (time to complete) | Result |
| --- | --- | --- | --- |
| You want the Nike Airforces for a trip on Friday. Add them to your cart. | | | |
| You added the Nike Airforces by mistake. Remove them from your cart. | | | |
| You're ready to buy the Nike Airforces. Take them to checkout. | | | |
| You're about to pay. Say what is in your cart and what you will be charged. | | | |
| You're buying the Nike Airforces. Pay with the card you were given. | | | |
| You just finished checkout. Show that the payment went through. | | | |

Pilot the scored tasks once before scoring anyone.
```

A single task uses the same shape: one area, one row, one participant row. Final Result stays `—` until there are counts.

## Rules

1. Learn the feature before writing tasks. A feature name is the brief, not a single task.
2. The outcome scale appears once. The three sentences stay verbatim there. They do not appear in table cells.
3. One table per feature area. Columns are Goal, Task, Start, Done when, Final Result. Final Result stays `—` until counts exist, then it is De-risked, Minor Risk, or Major Risk.
4. One participant sheet. Columns are Task, Notes, TTC (time to complete), Result. The Task cell is the same full sentence as the plan, not a short name. Result is Clean, Difficult, or Blocked. Copy the sheet per person. Do not fill Notes, TTC, or Result in advance.
5. The Task describes the outcome in the person's words. It does not name a page, a label, or a control. Setup holds the shared card, account, and product.
6. Every row has its own Start, so later tasks are still scoreable after an earlier failure.
7. Done when is checked in the product. Their word is not the result.
8. With fewer than 8 people, Final Result includes the count. The band labels these sessions. Notes and TTC do not move it.
9. A missing flow is an ordinary move you looked for and did not find. Its table is Missing, Goal, Task. It is not scored, and it does not name the control to add.
10. Do not list missing flows for a product you did not see. Do not call an intentional non-feature a gap.
11. End with the pilot line. Do not add a recruiting plan, a discussion script, a satisfaction survey, or a redesigned screen unless asked.
