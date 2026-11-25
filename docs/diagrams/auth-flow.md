# Auth & Onboarding — Flow Diagrams

Four views of the auth architecture (prose: [../auth-architecture.md](../auth-architecture.md)).

---

## 1. Components

```mermaid
flowchart LR
    Browser["Client (Next.js)"]
    subgraph Server["server (FastAPI)"]
        AuthAPI["auth / orgs / invitations / session / documents routers"]
        Sec["security deps: session · tenant_context · require_permission"]
        Svc["services: identity · invitations · authz"]
        Ports["ports: IdentityProvider · SessionStore · *Repo · EmailSender"]
    end
    Google["Google OAuth 2.0"]
    Redis[("Redis sessions")]
    PG[("PostgreSQL: identity plane + tenant-data plane (RLS)")]
    Email["Resend (prod) / Log (dev)"]

    Browser -->|cookie| AuthAPI
    AuthAPI --> Sec --> Svc --> Ports
    Ports -->|IdentityProvider| Google
    Ports -->|SessionStore| Redis
    Ports -->|repos| PG
    Ports -->|EmailSender| Email
```

---

## 2. Worker invite → accept

```mermaid
sequenceDiagram
    actor Admin
    participant API as server
    participant DB as Postgres
    participant Mail as EmailSender
    actor Worker
    participant Google

    Admin->>API: POST /orgs/{id}/invitations (email, grants) [users:manage]
    API->>DB: create invited user + invited memberships + invitation (token hashed)
    API->>Mail: send tokenised link
    Mail-->>Worker: invite email

    Worker->>API: GET /auth/login
    API-->>Worker: redirect to Google (state + PKCE)
    Worker->>Google: consent
    Google-->>API: code → GET /auth/callback
    API->>Google: exchange code (PKCE)
    Google-->>API: id_token (sub, verified email)
    API->>DB: match invite by email → activate memberships
    API->>DB: create Redis session (active org/company)
    API-->>Worker: session cookie + redirect to app
```

---

## 3. Self-serve organization

```mermaid
sequenceDiagram
    actor User
    participant API as server
    participant DB as Postgres

    User->>API: Google sign-in (no matching invite) → new active user
    User->>API: POST /orgs (name, type)
    API->>DB: create org + creator org_admin membership
    API->>DB: session.active_org = org
    User->>API: POST /orgs/{id}/companies (name, GSTIN→state, PAN, FY)
    API->>DB: create company
    API->>DB: session.active_company = company
    API-->>User: ready → dashboard
```

---

## 4. Request lifecycle (tenant-data)

```mermaid
flowchart TD
    A["Request + session cookie"] --> B{"valid session?"}
    B -- no --> B401["401"]
    B -- yes --> C["open 1 DB transaction (get_db)"]
    C --> D["tenant_context: set RLS GUCs<br/>app.current_org_id / current_company_id"]
    D --> E{"has permission<br/>for active company?"}
    E -- no --> E403["403"]
    E -- yes --> F["handler runs query"]
    F --> G["Postgres RLS filters rows<br/>to active org + company"]
    G --> H["commit"]
```
