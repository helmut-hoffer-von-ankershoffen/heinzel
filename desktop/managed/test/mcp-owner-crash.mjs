// A fictional app: hosts the desktop owner, starts its server through the socket, prints the receipt and waits to be
// killed. Its parent test kills it with SIGKILL, as a crash would, and checks the server goes with it.
import { createConnection } from "node:net";
import { join } from "node:path";
import { createMcpOwner } from "../../src/mcp-owner.js";

const [root, config, executable] = process.argv.slice(2);
const owner = createMcpOwner({ profileRoot: join(root, "p"), configFolder: config, executable: () => executable });
if (!(await owner.start())) process.exit(2);
const socket = createConnection({ path: join(config, "mcp-owner", "control.sock") });
let answer = "";
socket.setEncoding("utf8");
socket.on("data", (chunk) => {
  answer += chunk;
});
socket.on("end", () => process.stdout.write(answer));
socket.write('{"version":1,"op":"start"}\n');
setInterval(() => {}, 1000);
