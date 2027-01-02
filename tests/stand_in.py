import http.server
import json
import re
import threading
import time

script = []
seen = []
notes = []
answers = []
short = []


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        question = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(question)
        if answers and '"better"' in json.dumps([question.get("response_format"), question.get("json_schema")]):
            step = {"text": answers.pop(0)}
        elif question.get("response_format") or "json_schema" in question:
            step = {"text": json.dumps({"notes": notes, "messages": short, "title": "A title", "user_facts": [], "lessons": [], "tips": [], "skill": {"title": "", "steps": ""}})}
        else:
            step = script.pop(0) if script else {"text": "All done."}
            step = step(question) if callable(step) else step
        if step.get("status"):
            self.send_response(step["status"])
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": step["text"]}}).encode())
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            for word in re.findall(r"\S+\s*", step.get("text", "")):
                self.event({"content": word})
                time.sleep(step.get("slow", 0))
            for place, (name, values) in enumerate(step.get("calls", [])):
                self.event({"tool_calls": [{"index": place, "id": f"call{time.time_ns()}", "function": {"name": name, "arguments": values if isinstance(values, str) else json.dumps(values)}}]})
            self.event({}, step.get("finish") or ("tool_calls" if step.get("calls") else "stop"))
            if step.get("prompt"):
                self.wfile.write(("data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": step["prompt"], "completion_tokens": 10}}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass

    def event(self, delta, finish=None):
        self.wfile.write(("data: " + json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n").encode())
        self.wfile.flush()


def start():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"
