"""Compact multipart connection email. All dynamic HTML values are escaped."""
from html import escape


def connection_email(token: str, endpoint: str, expires_at: str) -> tuple[str, str]:
    url = endpoint.removesuffix('/mcp').rstrip('/') + '/onboarding.md'
    return 'Connect to MARU — discover your shared files', f'''Welcome to MARU
Search your shared files with your AI agent.

COPY THIS INTO YOUR AGENT
Read {url} and help me connect to MARU.

YOUR API TOKEN
{token}
Expires: {expires_at}
Use this token for Bearer authentication. Keep it private, like a password.

MCP endpoint: {endpoint}
Transport: Streamable HTTP

Once connected, ask: Show me the storages I can access in MARU.
Need help? Contact the administrator who invited you.
'''


def connection_email_html(token: str, endpoint: str, expires_at: str) -> str:
    url = endpoint.removesuffix('/mcp').rstrip('/') + '/onboarding.md'
    prompt = escape(f'Read {url} and help me connect to MARU.')
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;background:#f3f5f8;color:#172033;font-family:Arial,Helvetica,sans-serif;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;background:#ffffff;border:1px solid #e1e6ee;border-radius:16px;">
<tr><td style="padding:32px;">
<p style="margin:0 0 16px;color:#3464de;font-size:13px;font-weight:bold;letter-spacing:2px;">MARU</p>
<h1 style="margin:0 0 12px;font-size:28px;">Your shared files, one conversation away.</h1>
<p style="margin:0 0 28px;color:#536176;line-height:1.6;">Connect MARU to your AI client to find and download the files you can access.</p>
<h2 style="font-size:16px;margin:0 0 12px;">1. Copy this into your agent</h2>
<div style="padding:18px;background:#edf3ff;border:1px solid #cbdcff;border-radius:8px;font-size:15px;line-height:1.7;overflow-wrap:anywhere;">{prompt}</div>
<p style="margin:12px 0 28px;font-size:13px;color:#536176;">Your agent can guide you through the connection setup.</p>
<h2 style="font-size:16px;margin:0 0 12px;">2. Use your API token</h2>
<div style="padding:16px;background:#f5f7fa;border:1px solid #e1e6ee;border-radius:8px;font-family:monospace;font-size:14px;overflow-wrap:anywhere;word-break:break-all;">{escape(token)}</div>
<p style="font-size:12px;color:#536176;line-height:1.6;">Expires: {escape(expires_at)}<br>Use this token for Bearer authentication. Keep it private, like a password.</p>
<p style="margin:20px 0;font-size:13px;line-height:1.7;overflow-wrap:anywhere;"><strong>MCP endpoint</strong><br>{escape(endpoint)}<br><strong>Transport:</strong> Streamable HTTP</p>
<h2 style="font-size:16px;margin:24px 0 12px;">3. Try your first question</h2>
<p style="margin:0 0 24px;line-height:1.6;">“Show me the storages I can access in MARU.”</p>
<a href="{escape(url, quote=True)}" style="display:inline-block;background:#3464de;color:#ffffff;text-decoration:none;padding:12px 20px;border-radius:8px;font-weight:bold;">Connection guide</a>
<p style="margin:28px 0 0;font-size:12px;line-height:1.6;color:#69768a;">Need help? Contact the administrator who invited you.</p>
</td></tr></table></td></tr></table></body></html>'''
