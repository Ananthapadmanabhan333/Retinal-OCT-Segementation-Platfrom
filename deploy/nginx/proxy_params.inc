# Shared proxy settings. The API trusts X-Forwarded-For only from this proxy on the internal
# network (RLS_BEHIND_PROXY=1), so per-client rate limits and audit IPs stay correct.
proxy_http_version 1.1;
proxy_set_header Host $host;
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto https;
proxy_set_header X-Request-ID $request_id;
proxy_set_header Connection "";
proxy_buffering off;
proxy_request_buffering off;
