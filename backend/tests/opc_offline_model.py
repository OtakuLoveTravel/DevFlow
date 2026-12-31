"""离线复验专用。只允许一次演练的父进程在回环端口调用一个固定的本机 MLX 模型。"""
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
import json
from pathlib import Path
import secrets
import sys


def main() -> None:
    from mlx_lm import load, stream_generate

    if (not sys.stdin.isatty() and sys.argv[1:2] == ["--synthetic-only"] and len(sys.argv) == 3):
        key = sys.stdin.readline().strip()
    else:
        raise SystemExit("请用本机合成演练脚本启动")
    if len(key) < 32:
        raise SystemExit("缺少本轮调用凭据")
    weights = Path(sys.argv[2]).resolve(strict=True)
    if not (weights / "config.json").is_file() or not any(weights.glob("*.safetensors")):
        raise ValueError("请指定已在本地准备的模型目录")
    model, tokenizer = load(str(weights), tokenizer_config={"trust_remote_code": False})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if (self.path != "/v1/chat/completions"
                    or not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + key)):
                self.send_error(403)
                return
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 100000:
                self.send_error(400)
                return
            data = json.loads(self.rfile.read(length))
            if (set(data) != {"model", "messages", "temperature", "max_tokens", "stream"}
                    or data["model"] != "local-test" or data["temperature"] != 0 or data["stream"]
                    or not 0 < data["max_tokens"] <= 3072
                    or [m["role"] for m in data["messages"]] != ["system", "user"]):
                self.send_error(422)
                return
            prompt = tokenizer.apply_chat_template(data["messages"], tokenize=False, add_generation_prompt=True)
            content = ""
            for part in stream_generate(model, tokenizer, prompt, max_tokens=data["max_tokens"]):
                content += part.text
            response = dict(choices=[dict(message=dict(role="assistant", content=content),
                                          finish_reason=part.finish_reason)],
                            usage=dict(prompt_tokens=part.prompt_tokens, completion_tokens=part.generation_tokens))
            raw = json.dumps(response, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        # 仅由测试夹具从专用匿名管道读取，禁止把启动握手写入日志。
        config = json.loads((weights/"config.json").read_text(encoding="utf-8"))
        print(json.dumps(dict(port=server.server_port, name=config["model_type"],
                              mlx=version("mlx"), mlx_lm=version("mlx-lm"))), flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
