# Privacy and ethics

This document describes what personal data Grocery List handles, how the principles in the EU's data protection
regulation (GDPR) are applied, and what ethical questions the application raises. It is a student project and this is our
own assessment, not legal advice. The technical protection is described in [Security](security.md).

## 1. What data we store

| Data | Where | Why | Removed when |
| --- | --- | --- | --- |
| Username, password (hashed) | Keycloak | To log in | The account is deleted |
| Email, first and last name | Keycloak | Part of Keycloak's standard registration form. Our services never use them | The account is deleted |
| User id and username | `users_db`, `lists_db`, `items_db` | To show who owns, shares and adds things | The account is deleted |
| Lists, items, recipe links and imported recipes | `lists_db`, `items_db`, `recipes_db` | The purpose of the application | The list is deleted, or its owner's account |
| Who is a member of which list | `lists_db`, `items_db` | To decide who may see and change it | The member leaves or is removed, or the list or account is deleted |
| Notifications about invitations | `notifications_db` | To tell people they were invited | The receiver's account is deleted |
| Saved events (`outbox`) | `users_db`, `lists_db`, `recipes_db` | To deliver events between services | Never, see section 6 |
| IP addresses | Log files | Can appear in the web servers' logs | The logs are rotated or the pod is removed |

**Cookies:** Keycloak sets cookies that keep the user logged in. They are necessary for the login. The application has no
tracking, analytics or advertising.

**Who receives data:** No personal data is sold or shared with other companies. If a user opens a recipe link, their
browser visits that website, which then sees their IP address as with any visit. If a user imports a recipe, our server
fetches the page instead. The website sees the server's address and nothing about the user.

## 2. Legal basis and consent
GDPR requires a legal reason for handling personal data. Consent is one of six.

- **The account and the lists: performance of a contract** (Article 6(1)(b)). A user signs up to create and share lists, and
  this cannot be done without storing them and knowing who the user is. Consent would not suit this, because it must be
  possible to refuse consent and still use the service.
- **Logs: legitimate interest** (Article 6(1)(f)), to find faults and misuse.
- **Consent** would be needed for anything beyond this, such as statistics, marketing or tracking. We do none of it,
  so there is no consent box.

What the user decides for themselves:
- They choose to register, and can delete the account at any time.
- They choose who may see each list, and if that person may change it.
- They can leave any list that they were invited to.

## 3. How the GDPR principles are applied

| Principle | In Grocery List |
| --- | --- |
| Purpose limitation | The data is only used to run the lists |
| Data minimisation | Our own databases store a user id and a username, but no email, real name or password. Services mostly send ids to each other, and each stores only what it needs |
| Accuracy | The username is updated from Keycloak every time the user opens the app. Copies on existing lists are not |
| Storage limitation | Deleting an account or a list deletes the data in all services |
| Integrity and confidentiality | HTTPS, login, permissions per list, and hashed passwords |
| Accountability | This document, and automatic tests of the account deletion |

**Privacy by design.** A new list is private until the owner invites someone. The person invited gets no more access than
the owner chooses. The user search needs at least two characters, shows at most 20 usernames and never shows an email
address or a real name.

## 4. The user's rights

| Right | How |
| --- | --- |
| Access | Users see their own lists, items and username in the application |
| Rectification | Lists and items can be edited |
| Erasure | The button **Delete account** (below) |
| Data portability | The API returns the user's data as JSON, but there is no export button |
| Restriction and objection | No automatic function. Would have to be handled by hand |

### What happens when an account is deleted
1. The user presses **Delete account** and confirms.
2. user-service deletes the profile and the Keycloak account, including email, name and password. If Keycloak fails,
   nothing is deleted and the user is asked to try again.
3. user-service sends the event `user.deleted`, and the other services delete their part:
   - **list-service** deletes the user's own lists, and their membership of other people's lists.
   - **item-service** deletes the items on those lists. Items the user added to someone else's list stay, because the
     others still need them, but the link to the user is removed.
   - **notification-service** deletes the user's notifications.
   - **recipe-service** deletes the recipes on the user's own lists. It hears this from list-service, as `list.deleted`.
     Recipes do not say who imported them.

If a service is down at that moment, the event waits in RabbitMQ and is handled when the service is back. We tested the
whole flow on a local copy on 28 December 2026. The account, lists, items and memberships were gone in all databases. What
was left is listed in section 6.

## 5. Ethical analysis

### How sensitive is a grocery list?
A list looks harmless, but says more than one might think. Food can reveal an allergy or a diabetes diagnosis, a religion
(halal or kosher food), a pregnancy (nappies) or an alcohol problem. Health and religion are special categories in GDPR
(Article 9). Over time, lists also show habits, finances and how many people live in a home. We never analyse the content,
and we treat every list as private even though most are not sensitive.

### Who could be harmed?

| Situation | Risk | What we do | What remains |
| --- | --- | --- | --- |
| Shared lists | A controlling partner or relative can follow what someone adds and when they shop | Any member can leave a list. Only members can see it | The application cannot know if someone was pressured to join |
| Invitations | A person is added without being asked, and a list title can be offensive | They can leave the list | There is no way to accept or decline first, and no way to block someone |
| User search | A logged-in user can find out if a username exists | Only usernames are shown, and only a few | A user who picks their real name as username can be found by it |
| Account deletion | Others lose a shared list when its owner leaves | The user is warned before confirming | Ownership cannot be handed over |
| Administrators | The people running the system can read all lists in the database | Only those who run the server have access | The content is not end-to-end encrypted |

### Conflicting interests
**The person who leaves against those who stay.** When someone deletes their account, we delete their own lists although
others may use them, because the right to erasure weighs more. For items on other people's lists we chose the opposite:
the item stays, but without a name. "Milk" on its own says nothing about who wrote it.

**Convenience against privacy.** Showing who added an item helps a household, but it also lets people monitor each other. We
kept it, because the members have chosen to share a list. The application does not show *when* an item was added.

**Importing recipes against those who wrote them.** A list of ingredients is mostly facts, but the text of the instructions can
be protected by copyright, and the website may earn its money from visitors. The import therefore only happens when a user
asks for one page, the recipe is only shown to the members of the list, and there is always a link to the source. The service
says what it is when it asks for a page, and if a website refuses, we do not try to get around it. A public service would need
to look more closely at the websites' terms.

## 6. Known limitations
These would have to be solved before real use:
- **A deleted user's name can remain in two places.** Notifications already sent to others contain it as text ("bob added you
  to..."), and so do old invitation events in `outbox`. Fix: store the user id instead of the name, and delete events some
  time after they are sent.
- **The id of the person who imported a recipe stays in `outbox`** in `recipes_db`, because it is part of the event. The same
  fix would solve it.
- **No privacy notice in the application.** GDPR requires that users are informed when their data is collected.
- **Keycloak asks for email and real name**, although our services do not use them. The fields could be made optional or
  removed.
- **No automatic deletion of inactive accounts.**
- **No age check.** In Sweden, children under 13 need a parent's approval when consent is the legal basis. A real service
  would need an age policy.
- **No export button** for the user's data.
