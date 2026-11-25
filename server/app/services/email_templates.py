"""Invite email rendering — branded HTML + plaintext (plan 0002 follow-up).

Pure functions: given already-resolved display fields, produce (subject, text,
html). The HTML interpolates **escaped** values (markupsafe) into a fixed,
email-client-safe template; the subject and plaintext use the raw values (they
are not HTML). User-facing copy says "Ledgerline" (the approved product name);
"LedgerFlow" is the internal codebase name.

No template engine (no Jinja) — simple ``{{placeholder}}`` string replacement,
so the template is inert data and the only dynamic input is the escaped values.
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from markupsafe import escape

# Human-readable role names (keys match app.services.authz / the roles table).
ROLE_DISPLAY = {
    "org_admin": "Organization Admin",
    "ca_professional": "CA / Tax Professional",
    "accountant": "Accountant",
    "business_owner": "Business Owner",
    "finance_manager": "Finance Manager",
    "auditor": "Auditor",
    "data_entry_operator": "Data Entry Operator",
    "platform_admin": "Platform Administrator",
}


def _article(word: str) -> str:
    """"a"/"an" for a human role name (by leading letter — good enough here)."""
    return "an" if word[:1].lower() in "aeiou" else "a"


def invite_labels(grants_resolved: List[Tuple[str, Optional[str]]]
                  ) -> Tuple[str, str]:
    """(role_label, company_label) for the invite copy.

    ``grants_resolved`` is a list of (role_key, company_name_or_None) — a None
    company name means an org-scoped grant (all companies). One grant reads
    naturally ("an Accountant" for "Sunrise"); several collapse to a neutral
    "a team member" for "N companies".
    """
    if len(grants_resolved) == 1:
        role_key, company_name = grants_resolved[0]
        role_name = ROLE_DISPLAY.get(role_key, role_key.replace("_", " ").title())
        role_label = f"{_article(role_name)} {role_name}"
        company_label = company_name or "all companies"
        return role_label, company_label
    # multiple grants
    named = [c for _r, c in grants_resolved if c]
    if named and len(named) == len(grants_resolved):
        company_label = f"{len(named)} companies"
    else:
        company_label = "all companies"
    return "a team member", company_label


def invite_email(*, inviter_name: str, org_name: str, role_label: str,
                 company_label: str, accept_url: str, expires_on: str
                 ) -> Tuple[str, str, str]:
    """Render (subject, text, html) for an invitation email."""
    subject = f"{inviter_name} invited you to {org_name} on Ledgerline"

    text = _TEXT_TEMPLATE
    for key, raw in (("inviter_name", inviter_name), ("org_name", org_name),
                     ("role_label", role_label), ("company_label", company_label),
                     ("accept_url", accept_url), ("expires_on", expires_on)):
        text = text.replace("{{" + key + "}}", raw)

    html = _HTML_TEMPLATE
    for key, raw in (("inviter_name", inviter_name), ("org_name", org_name),
                     ("role_label", role_label), ("company_label", company_label),
                     ("accept_url", accept_url), ("expires_on", expires_on)):
        html = html.replace("{{" + key + "}}", str(escape(raw)))

    return subject, text, html


_TEXT_TEMPLATE = (
    "{{inviter_name}} has invited you to join {{org_name}} on Ledgerline as "
    "{{role_label}} for {{company_label}}.\n\n"
    "Accept your invitation by signing in with Google:\n{{accept_url}}\n\n"
    "This invitation expires on {{expires_on}}. If you weren't expecting this, "
    "you can ignore this email — no account is created until you accept.\n\n"
    "Ledgerline · Accounting & GST automation\n"
)


_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta http-equiv="X-UA-Compatible" content="IE=edge">
  <meta name="x-apple-disable-message-reformatting">
  <title>You've been invited to Ledgerline</title>
  <!--[if mso]><noscript><xml><o:OfficeDocumentSettings><o:PixelsPerInch>96</o:PixelsPerInch></o:OfficeDocumentSettings></xml></noscript><![endif]-->
  <style>
    a { text-decoration: none; }
    @media only screen and (max-width: 620px) {
      .lf-container { width: 100% !important; }
      .lf-pad { padding-left: 24px !important; padding-right: 24px !important; }
    }
  </style>
</head>
<body style="margin:0; padding:0; background-color:#faf6f2;">
  <div style="display:none; max-height:0; overflow:hidden; opacity:0; font-size:1px; line-height:1px; color:#faf6f2;">
    {{inviter_name}} invited you to join {{org_name}} on Ledgerline.&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
  </div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#faf6f2;">
    <tr>
      <td align="center" style="padding:32px 16px;">
        <table role="presentation" class="lf-container" width="600" cellpadding="0" cellspacing="0" border="0" style="width:600px; max-width:600px; background-color:#ffffff; border:1px solid #ece2d9; border-radius:10px;">
          <tr>
            <td class="lf-pad" style="padding:32px 36px 0 36px; font-family:'IBM Plex Serif', Georgia, 'Times New Roman', serif; font-size:20px; font-weight:600; color:#b85c38;">
              Ledgerline
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:24px 36px 0 36px; font-family:'IBM Plex Serif', Georgia, 'Times New Roman', serif; font-size:22px; font-weight:500; color:#2a2320;">
              You've been invited
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:16px 36px 0 36px; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:15px; line-height:24px; color:#2a2320;">
              {{inviter_name}} has invited you to join <strong style="font-weight:600;">{{org_name}}</strong> on Ledgerline as {{role_label}} for {{company_label}}.
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:14px 36px 0 36px; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:15px; line-height:24px; color:#5f5e5a;">
              Ledgerline is the accounting &amp; GST workspace your team uses to process invoices, post vouchers, and file returns. Accept the invite to set up your access.
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:28px 36px 0 36px;">
              <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td align="center" bgcolor="#b85c38" style="border-radius:8px;">
                    <!--[if mso]>
                    <v:roundrect xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w="urn:schemas-microsoft-com:office:word" href="{{accept_url}}" style="height:44px;v-text-anchor:middle;width:220px;" arcsize="18%" strokecolor="#b85c38" fillcolor="#b85c38">
                    <w:anchorlock/>
                    <center style="color:#ffffff;font-family:Arial,sans-serif;font-size:15px;font-weight:bold;">Accept invitation</center>
                    </v:roundrect>
                    <![endif]-->
                    <!--[if !mso]><!-- -->
                    <a href="{{accept_url}}" target="_blank" style="display:inline-block; padding:12px 28px; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:15px; font-weight:600; color:#ffffff; background-color:#b85c38; border-radius:8px;">Accept invitation</a>
                    <!--<![endif]-->
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:24px 36px 0 36px; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:13px; line-height:20px; color:#8c8077;">
              This invitation expires on {{expires_on}}. If the button doesn't work, copy and paste this link into your browser:
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:6px 36px 0 36px; font-family:'IBM Plex Mono', Consolas, 'Courier New', monospace; font-size:13px; line-height:18px; color:#b85c38; word-break:break-all;">
              <a href="{{accept_url}}" target="_blank" style="color:#b85c38;">{{accept_url}}</a>
            </td>
          </tr>
          <tr>
            <td class="lf-pad" style="padding:28px 36px 32px 36px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr><td style="border-top:1px solid #ece2d9; font-size:0; line-height:0;">&nbsp;</td></tr>
              </table>
              <p style="margin:16px 0 0 0; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:12px; line-height:19px; color:#b3a89f;">
                You're receiving this because {{inviter_name}} invited you to Ledgerline. If you weren't expecting this, you can safely ignore this email — no account is created until you accept.
              </p>
              <p style="margin:10px 0 0 0; font-family:'IBM Plex Sans', Arial, Helvetica, sans-serif; font-size:12px; line-height:19px; color:#b3a89f;">
                Ledgerline · Accounting &amp; GST automation
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""
