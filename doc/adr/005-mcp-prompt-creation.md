# ADR-005: Creating prompts through MCP

**Status:** in review

Agents that use the MCP service from [002 Separate MCP
service](./002-mcp-service.md) must be able to save a prompt for the user, not
only read them. Some users will only ever use MCP and never visit the website.
This architecture design record documents how a prompt made through MCP is
created, and how MCP authenticates to Kik-OS to do that.

## Requirements

- *Must* create the prompt exactly as the website does: the title,
  description, tags and category the model makes when they are empty, the tag
  keys, the embedding and the schema the prompt lives in.
- *Must* create the prompt as the user, in the organization of that user.
- *Must* work for a user who never signed in to the website.
- *Must* record whether a prompt was made through MCP or the website. This is
  not shown in the user interface.
- *Should* keep MCP's database access read-only.
- *Should* not show more scopes on the consent screen of Keycloak.

## Decision

MCP passes the prompt and the user's access token to Kik-OS, which creates it.

- A new optional client scope `prompt:write` adds the audiences
  `prompt-gallery-api` (MCP) and `potj-web-api` (Kik-OS) to the access token.
  MCP clients can request it; the web client does not. `prompt:read` and
  `prompt:write` are not shown on the consent screen.
- MCP offers a `prompt_create` tool, over HTTP only (not over stdio, which
  has no user token). It requires the `prompt:write` scope and forwards the
  user's bearer token to `POST /api/prompts/` on the website.
- kik-oidc validates the token against the JWKS of the realm (issuer,
  expiry, audience `potj-web-api`, scope `prompt:write`). It gives the claims
  of the token to the same backend as a sign-in on the website, so a user
  who never visited the website is created, linked and made a member of
  their organization as on a first sign-in. No session is made.
- kik-prompts creates the prompt as a draft of the user, with the same code
  as Save on the website, and sets `created_via` to `mcp` (`web` otherwise).
  A prompt in which the privacy check finds something personal is refused:
  on the website the user decides about that, an agent cannot.

```mermaid
sequenceDiagram
    autonumber
    actor A as Agent
    participant MCP
    participant K as Kik-OS
    participant I as Keycloak
    participant SQL@{ "type" : "database" } AS Database

    A ->>+ MCP: prompt_create (Bearer token)
    MCP ->> MCP: Validate token, check prompt:write
    MCP ->>+ K: POST /api/prompts/ (same Bearer token)
    K ->> I: JWKS (cached)
    K ->> K: Validate token, find or create the user
    K ->> K: Title, description, tags, category (model)
    K ->> SQL: Insert draft, created_via = mcp
    K ->>- MCP: 201 with the prompt
    MCP ->>- A: Prompt with its link
```

## Consequences

- An access token with `prompt:write` is valid at MCP and at the API of
  Kik-OS. If it leaks, it can be used to create prompts for its user. ADR-004
  already noted that each further API widens the audience of a token.
- Only `/api/prompts/` accepts bearer tokens; the rest of the website still
  requires a session.
- Creating a prompt takes as long as Save on the website, several model
  calls, so MCP waits up to 90 seconds.
- Users who only use MCP get a Kik-OS account on their first
  `prompt_create`, with the same rules as a first sign-in.
- The consent screen no longer says that an agent may read or create
  prompts. The user grants that implicitly by connecting the agent to the
  MCP service.

## Rejected alternatives

### Creating the prompt in MCP

MCP would need write access to the database, and a copy in Go of the logic
of kik-prompts: the model calls, the tags, the categories, the embedding and
the schema of a prompt. The two would drift apart.

### Keycloak token exchange

As in ADR-004: MCP would exchange the user's token for a token for Kik-OS
only ([RFC 8693](https://datatracker.ietf.org/doc/html/rfc8693)). That limits
the impact of a leaked token, but needs changes to the Keycloak clients, an
extra round trip, and code to exchange tokens. Prompts are seldom created, so
we accept the wider token for now.

### A shared API key

Kik-OS would have to trust MCP about which user and organization a request is
for, which fails the per-user requirement.
