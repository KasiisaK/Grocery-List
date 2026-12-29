# Security

This document describes how the application protects its data: who gets in, how common attacks are stopped, and how
the HTTPS certificate is handled. What personal data we store, and why, is in
[Privacy and ethics](privacy-and-ethics.md).

## 1. Overview

| Threat | Protection |
| --- | --- |
| Someone uses the API without logging in | Every endpoint with user data requires a valid token from Keycloak |
| A user opens or changes someone else's list | The user's role on the list is checked on every request |
| SQL injection | Values are never put into the SQL text. They are sent as separate parameters |
| Cross-site scripting (XSS) | React shows user input as text, and links must be `http` or `https` |
| A recipe link makes the server open internal addresses (SSRF) | Only public addresses are allowed, checked again for every redirect |
| Someone listens to the traffic | HTTPS for all visitors, with a certificate that renews automatically |
| Passwords leak through Git | Passwords are kept in a Kubernetes Secret and a local `.env` file, never in the repository |

## 2. Login and permissions
**Login** is handled by Keycloak with OpenID Connect, which is built on OAuth 2.0. The user types their password on
Keycloak's page, so our own code never sees it. The frontend uses the authorization code flow with PKCE, which makes a
stolen login code useless. The tokens are kept in memory only, not in the browser's local storage.

**Every service checks the token itself** (`services/common/auth.py`). It checks the signature with Keycloak's public
key, the expiry time, who issued it, and that it was issued for our frontend. Otherwise the answer is 401.

**Permissions** are set per list:

| Role | See the list | Change items | Edit or delete the list, manage members |
| --- | :---: | :---: | :---: |
| Owner | Yes | Yes | Yes |
| Editor | Yes | Yes | No |
| Viewer | Yes | No | No |

- The user id always comes from the verified token, never from the request, so nobody can pretend to be someone else.
- Someone with no access to a list gets 404, not 403. This way they cannot find out which lists exist.
- The frontend hides buttons a user may not use, but that is only for convenience. The services make the decision.

**user-service has its own Keycloak account** for deleting logins. It has only the role `manage-users`, so the service
never needs the Keycloak admin password.

## 3. SQL injection
In an SQL injection attack, someone types SQL code into an input field and hopes that the server runs it.

**Values are always parameters.** The SQL text and the values are sent to PostgreSQL separately, so a value can never
be read as SQL:

```python
conn.execute("SELECT id, username FROM users WHERE id = %s", (user_id,))
```

`%s` is not text formatting here. It marks where the database driver (psycopg) should use the value.

**Column names come from our code.** When a list or an item is updated, the SQL text depends on which fields were sent.
Only names from a fixed list in the code are used (`LIST_FIELDS` and `ITEM_FIELDS`). Unknown fields are ignored.

**Search text is escaped.** `%` and `_` have a special meaning in a `LIKE` search. They are escaped, so searching for
`%%` does not list every user.

**Input is validated first** (`services/common/validation.py`): type, length and range. Ids in the address must be
integers or UUIDs. The database has its own constraints as a last line of defence.

## 4. Cross-site scripting (XSS)
In an XSS attack, someone saves JavaScript in, for example, a list title, and it runs in the browser of everyone who
opens the list. This matters here because lists are shared.

- **React shows values as text.** `<script>` in a title is displayed as those characters and is not run. The code never
  uses `dangerouslySetInnerHTML`, which would turn this protection off.
- **Recipe links must start with `http://` or `https://`.** React does not protect against links such as
  `javascript:...`, so the server rejects them.
- **Links open safely.** `rel="noopener noreferrer"` stops the opened page from controlling our page or seeing
  where the visitor came from.
- **The API answers with JSON**, which browsers do not run as a web page.

## 5. Links that the server opens (SSRF)
When a user imports a recipe, recipe-service downloads the page. Without protection, a user could type a link such as
`http://rabbitmq:15672` and make the service open something that only the inside of the cluster can reach. This is called
server-side request forgery. The protection is in `services/recipe-service/page_fetcher.py`:

- **Only `http` and `https`, on ports 80 and 443.**
- **Only public addresses.** The host name is looked up, and if any of its addresses is private, local or reserved, the
  link is refused.
- **It connects to the address that was checked.** If the name was looked up again, an attacker's DNS server could give a
  harmless address first and an internal one the second time (DNS rebinding).
- **Redirects are followed one at a time**, at most five, with the same checks for each.
- **Limits:** 3 MB, about 15 seconds, and three downloads at once, so a slow or huge page cannot stop the service.

The page itself is never shown or run. Only the recipe's text is saved, HTML tags are removed, and React shows it as text.

## 6. Attacks we tested
These were tried on a local copy of the system on 28 December 2026:

| Attempt | Result |
| --- | --- |
| Create a list called `x'); DROP TABLE grocery_lists; --` | Saved as an ordinary title. The table was still there |
| Search for users with `' OR '1'='1` and with `%%` | No users returned |
| Ask for items with `list_id=1 OR 1=1` | 400 Bad Request |
| Create a list called `<img src=x onerror=alert(1)>` and an item called `<script>alert(2)</script>` | Shown as text in the browser. No script ran |
| Save the recipe link `javascript:alert(1)` | 400 Bad Request |
| Open and delete another user's list | 404 Not Found, nothing was deleted |

And these on 29 December 2026, for the recipe import:

| Attempt | Result |
| --- | --- |
| Import from `http://rabbitmq:15672/`, `http://postgres/`, `http://localhost/` and `http://169.254.169.254/` | 422, "That address is not allowed" |
| Import from a public website that redirects to `http://rabbitmq:15672/` | 422, "That address is not allowed" |
| Import from a website whose certificate is for another name | 422, the page was not downloaded |
| Import from a website that sends one character per second | 422 after 15 seconds |
| Import, change or remove a recipe as a viewer, or on another user's list | 403 for the viewer, 404 for the stranger |

The automated tests also check missing and invalid tokens, invalid input, blocked addresses, and what a viewer may do. They run
on every push.

## 7. HTTPS and certificates
The site uses HTTPS with a free certificate from Let's Encrypt. Nobody has to request, install or renew it by hand.

| Part | Job |
| --- | --- |
| Let's Encrypt | The certificate authority. Browsers trust the certificates it issues |
| cert-manager | Runs in the cluster. Requests, stores and renews the certificate |
| ClusterIssuer `letsencrypt-prod` | Tells cert-manager which authority to use and how to prove that we own the domain |
| Kubernetes Secret `grocery-tls-letsencrypt-prod` | Holds the certificate and its private key |
| Traefik (Ingress) | Uses the certificate to serve HTTPS |

### HTTP is redirected to HTTPS
Someone who opens `http://` is sent to the same address with `https://`, so no page or API call is answered unencrypted.
Traefik does this with a `redirectScheme` middleware in `deploy/grocery/templates/ingress.yaml`. To check it:

```bash
curl -I http://group-13-m7011e-ltu.se     # 308 Permanent Redirect, Location: https://...
```

### How a certificate is issued
```mermaid
sequenceDiagram
    participant ingress as Ingress (our Helm chart)
    participant cm as cert-manager
    participant le as Let's Encrypt
    participant traefik as Traefik

    ingress->>cm: This domain needs a certificate
    cm->>le: Request a certificate for the domain
    le-->>cm: Prove it: publish this code on the domain
    cm->>traefik: Publish the code at a temporary address
    le->>traefik: Fetch the code over HTTP, port 80
    traefik-->>le: The code
    le-->>cm: The certificate
    cm->>traefik: Save it in the Secret, Traefik loads it
```

This proof is called an HTTP-01 challenge. It needs port 80 to be open, also for renewals. The
redirect does not get in the way, because cert-manager publishes the code through its own temporary Ingress, which has no
redirect. All the application has to do is name the issuer in `deploy/grocery/templates/ingress.yaml`:

```yaml
annotations:
  cert-manager.io/cluster-issuer: letsencrypt-prod
```

### Automatic renewal
- cert-manager renews the certificate when **two thirds of its lifetime** has passed. Let's Encrypt certificates are valid
  for 90 days, so this is after about 60 days, with 30 days to spare.
- Let's Encrypt shortens the lifetime to 64 days from 10 February 2027. Nothing has to be changed, because cert-manager
  uses the certificate's actual lifetime.
- The renewed certificate replaces the old one in the same Secret, and Traefik starts using it without a restart.
- If a renewal fails, cert-manager tries again by itself with longer and longer waits.

### Checking the certificate
```bash
kubectl get certificate -n grocery-list                  # READY should be True
kubectl describe certificate -n grocery-list             # expiry date, next renewal and errors
kubectl get challenges -n grocery-list                   # only shows something while a request is in progress
```

**Test certificates first.** Let's Encrypt limits how many real certificates can be requested. When setting up a new
domain, set `clusterIssuer: letsencrypt-staging` in `values.yaml` until it works. Browsers do not trust those
certificates. The issuer's name is part of the Secret's name, so switching to `letsencrypt-prod` always gives a new
certificate.

## 8. Secrets
- On the cluster, passwords are in the Kubernetes Secret `grocery-secrets`, which is created by hand. The Helm chart
  only refers to it by name.
- Locally, they are in `.env`, which Git ignores.
- The GitHub Actions pipeline uses GitHub's own temporary token, so no registry password is stored.

A Kubernetes Secret is encoded, not encrypted. Anyone with administrator access to the cluster can read it.

## 9. Known limitations
- **No Content-Security-Policy header.** It would limit what a script could do if one got through anyway.
- **HTTPS ends at Traefik.** Traffic between the pods inside the cluster is not encrypted.
- **The API accepts calls from any website** (CORS `*`). Another site still cannot act as the user, because the token is
  not sent automatically as a cookie would be. It would be stricter to allow only our own domain.
- **No limit on the number of requests**, so the API is not protected against someone flooding it.
- **Only the application blocks internal addresses.** A Kubernetes NetworkPolicy for recipe-service would be a second
  layer, in case the check in the code had a bug.
- **The services share one PostgreSQL user**, so a break-in in one service could reach the other services' data.
