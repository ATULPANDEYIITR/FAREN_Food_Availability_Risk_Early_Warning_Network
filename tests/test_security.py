import asyncio

from faren.security import RequestBodyLimitMiddleware


def test_chunked_request_body_is_limited_without_content_length():
    messages = iter([
        {"type": "http.request", "body": b"123456", "more_body": True},
        {"type": "http.request", "body": b"789012", "more_body": False},
    ])
    sent = []
    called = []

    async def receive():
        return next(messages)

    async def send(message):
        sent.append(message)

    async def app(scope, receive, send):
        called.append(True)

    middleware = RequestBodyLimitMiddleware(app, max_bytes=10)
    asyncio.run(middleware(
        {"type": "http", "method": "POST", "headers": [(b"transfer-encoding", b"chunked")]},
        receive,
        send,
    ))

    assert not called
    assert sent[0]["status"] == 413
    assert b"size limit" in sent[1]["body"]


def test_request_body_limit_replays_valid_chunks_to_application():
    messages = iter([
        {"type": "http.request", "body": b"hello", "more_body": True},
        {"type": "http.request", "body": b"world", "more_body": False},
    ])
    sent = []
    received_by_app = []

    async def receive():
        return next(messages)

    async def send(message):
        sent.append(message)

    async def app(scope, receive, send):
        received_by_app.append(await receive())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = RequestBodyLimitMiddleware(app, max_bytes=10)
    asyncio.run(middleware(
        {"type": "http", "method": "POST", "headers": []},
        receive,
        send,
    ))

    assert received_by_app[0]["body"] == b"helloworld"
    assert sent[0]["status"] == 200
