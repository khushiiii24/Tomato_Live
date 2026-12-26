# AI usage log

- The road map update integrates local Ollama with Qwen 2.5 7B for tool selection. Verified a live customer question in the browser, including distance and estimated minutes from the selected order. Responses use server-rendered order facts and the model receives only question text and tool descriptions. The remote provider remains untested with real credentials.

- Codex reviewed the supplied AccioJob screenshots and the public landing page, drafted TOMATO-LIVE-PLAN.md, generated implementation and test files, ran local checks and diagnosed database connection exhaustion. The participant must review the generated work and independently verify any authorship declaration.
- Runtime support optionally uses a model to choose get_order, get_tracking or classify_delay. The server binds reads to the authorized order and constructs the final response from verified values. No write tools are exposed.
- Provider routing and failure were tested with a mock. Local runs did not use a live model key. Record further prompts, manual changes and verification here before submission.
- During local verification Codex added the slower live walkthrough, disposable integration runner, dynamic test ports and real timeout scenario. The dashboard was checked in the browser. Codex subsequently added provider selection, worker health checks and deployment probes. Docker verification succeeded via mirrored images. Qwen selected tracking and delay tools from the container. OpenAI tests used mocks.

- Codex adapted the deployment for Vercel Queues and Neon, added isolated synthetic dashboard sessions, and helped diagnose cold-start locking and load simulator failures. The original hosted deployment used a small multinomial Naive Bayes classifier trained on the explicit vocabulary in app/intent.py. It chooses a read-only order tool. Responses are assembled from authorized data. This remains the fallback if the LLM is unavailable. The local Ollama and optional OpenAI paths remain separate.


- Codex added CPU inference using the Apache-2.0 Qwen2.5-0.5B-Instruct GGUF release and llama.cpp. The model maps the question to one of three topics. Early letter-based prompts misrouted payments. The final prompt uses semantic labels and explicit corrections for ambiguous topics such as ETA. A fake delivery instruction is tested against a real PLACED order. The customer's question and order data are never sent to an external inference service in Qwen mode.
