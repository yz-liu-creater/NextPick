"""Send compatible chat requests through the upstream openai-python SDK."""

import requests


def complete(base, token, model, system, prompt, *, transport=None):
    import httpx2
    import openai

    # Don't forward the SDK's environment-derived headers to a different vendor.
    url = base.rstrip("/") + "/chat/completions"

    def restrict(request):
        if request.method != "POST" or request.url != httpx2.URL(url):
            raise ValueError("Unexpected model endpoint")
        for key in list(request.headers):
            if key.lower() not in (
                "host",
                "content-type",
                "content-length",
                "accept",
                "user-agent",
                "accept-encoding",
            ):
                del request.headers[key]
        if token:
            request.headers["Authorization"] = "Bearer " + token

    try:
        with httpx2.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            event_hooks={"request": [restrict]},
        ) as http:
            client = openai.OpenAI(
                api_key=token or "local",
                base_url=base.rstrip("/") + "/",
                http_client=http,
                timeout=httpx2.Timeout(60, connect=6),
                max_retries=0,
            )
            completion = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                stream=False,
            )
            return completion.choices[0].message.content
    except openai.APITimeoutError:
        raise requests.Timeout() from None
    except openai.APIConnectionError:
        raise requests.ConnectionError() from None
    except openai.APIStatusError as exc:
        response = requests.Response()
        response.status_code = exc.status_code
        raise requests.HTTPError(response=response) from None
