# Make the acceptance tests pass, round 1

Type: task
Status: open
Blocked by: —
Test first: no
Level: 2
Check: none the conductor runs the acceptance tests again once every ticket is resolved

Every ticket is resolved, but the acceptance tests fail. The tester wrote them in `plans/stepper-ui/acceptance/` from spec.md before the build, so they check what the product owner asked for, not how it was built. Fix the code so they pass. You may run them with `python3 -m pytest plans/stepper-ui/acceptance -q`.

If you are sure a test asks for something spec.md does not say, do not work around it, and do not change the test: the floor guard fails any change under `plans/stepper-ui/acceptance/`. Add a `## Ask: po` section to this ticket that names the test, what it expects and the spec.md line it disagrees with, and stop. The product owner rules on it. A test it rules wrong is left failing here and goes back to the tester once this ticket is resolved.

## Not in this ticket

- Any file under `plans/stepper-ui/acceptance/`.

## Done when

- `python3 -m pytest plans/stepper-ui/acceptance -q` passes, apart from tests the product owner ruled wrong in this ticket.
- commands.md's Test command passes.

## The failing run

        await self.app(scope, receive, _send)
    /home/claude/playwright-stepper-framework/stepper/ui/security.py:129: in __call__
        await self.app(scope, receive, send_with_headers)
    /usr/local/lib/python3.13/site-packages/starlette/middleware/exceptions.py:63: in __call__
        await wrap_app_handling_exceptions(self.app, conn)(scope, receive, send)
    /usr/local/lib/python3.13/site-packages/starlette/_exception_handler.py:53: in wrapped_app
        raise exc
    /usr/local/lib/python3.13/site-packages/starlette/_exception_handler.py:42: in wrapped_app
        await app(scope, receive, sender)
    /usr/local/lib/python3.13/site-packages/starlette/routing.py:676: in __call__
        await self.middleware_stack(scope, receive, send)
    /usr/local/lib/python3.13/site-packages/starlette/routing.py:697: in app
        await route.handle(scope, receive, send)
    /usr/local/lib/python3.13/site-packages/starlette/routing.py:282: in handle
        await self.app(scope, receive, send)
    /usr/local/lib/python3.13/site-packages/starlette/routing.py:65: in app
        await wrap_app_handling_exceptions(app, request)(scope, receive, send)
    /usr/local/lib/python3.13/site-packages/starlette/_exception_handler.py:53: in wrapped_app
        raise exc
    /usr/local/lib/python3.13/site-packages/starlette/_exception_handler.py:42: in wrapped_app
        await app(scope, receive, sender)
    /usr/local/lib/python3.13/site-packages/starlette/routing.py:62: in app
        response = await f(request)
                   ^^^^^^^^^^^^^^^^
    /home/claude/playwright-stepper-framework/stepper/ui/app.py:381: in start_runs
        async for chunk in request.stream():
    /usr/local/lib/python3.13/site-packages/starlette/requests.py:242: in stream
        message = await self._receive()
                  ^^^^^^^^^^^^^^^^^^^^^
    /usr/local/lib/python3.13/site-packages/starlette/testclient.py:302: in receive
        body = request.read()
               ^^^^^^^^^^^^^^
    _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 
    
    self = <Request('POST', 'http://127.0.0.1:8765/runs')>
    
        def read(self) -> bytes:
            """
            Read and return the request content.
            """
            if not hasattr(self, "_content"):
                assert isinstance(self.stream, typing.Iterable)
    >           self._content = b"".join(self.stream)
                                ^^^^^^^^^^^^^^^^^^^^^
    E           TypeError: sequence item 0: expected a bytes-like object, tuple found
    
    /usr/local/lib/python3.13/site-packages/httpx2/_models.py:488: TypeError
    =============================== warnings summary ===============================
    plans/stepper-ui/acceptance/test_interfaces.py::test_post_runs_answers_400_for_a_bad_name_and_queues_nothing
    plans/stepper-ui/acceptance/test_interfaces.py::test_twenty_names_in_one_post_are_accepted
    plans/stepper-ui/acceptance/test_interfaces.py::test_post_runs_answers_429_past_fifty_jobs_and_queues_nothing
      /usr/local/lib/python3.13/site-packages/httpx2/_models.py:423: DeprecationWarning: Use 'content=<...>' to upload raw bytes/text content.
        headers, stream = encode_request(
    
    -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
    =========================== short test summary info ============================
    FAILED plans/stepper-ui/acceptance/test_interfaces.py::test_post_runs_answers_400_for_a_bad_name_and_queues_nothing
    FAILED plans/stepper-ui/acceptance/test_interfaces.py::test_twenty_names_in_one_post_are_accepted
    FAILED plans/stepper-ui/acceptance/test_interfaces.py::test_post_runs_answers_429_past_fifty_jobs_and_queues_nothing
    3 failed, 132 passed, 3 warnings in 13.75s

## Answer
