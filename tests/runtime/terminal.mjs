import readline from 'node:readline';
import xterm from '@xterm/headless';

const { Terminal } = xterm;
let terminal;
let replies = [];
let sgrMouse = false;

function create(cols, rows) {
  terminal?.dispose();
  sgrMouse = false;
  terminal = new Terminal({ cols, rows, scrollback: 5000, allowProposedApi: true,
    windowOptions: { getWinSizeChars: true } });
  terminal.onData(data => replies.push(Buffer.from(data).toString('base64')));
  for (const [final, enabled] of [['h', true], ['l', false]]) {
    terminal.parser.registerCsiHandler({ prefix: '?', final }, params => {
      if (params.includes(1006)) sgrMouse = enabled;
      return false;
    });
  }
  terminal.parser.registerCsiHandler({ final: 't' }, params => {
    if (params[0] === 18) {
      replies.push(Buffer.from(`\x1b[8;${terminal.rows};${terminal.cols}t`).toString('base64'));
      return true;
    }
    return false;
  });
}

function snapshot() {
  const buffer = terminal.buffer.active;
  const lines = [];
  const cells = [];
  for (let y = 0; y < terminal.rows; y++) {
    const line = buffer.getLine(buffer.viewportY + y);
    lines.push(line?.translateToString(false) ?? '');
    const row = [];
    for (let x = 0; x < terminal.cols; x++) {
      const c = line?.getCell(x);
      row.push(c ? [c.getChars(), c.getWidth(), c.getFgColor(), c.getBgColor(),
        c.getFgColorMode(), c.getBgColorMode(), !!c.isBold(), !!c.isInverse(),
        !!c.isUnderline(), !!c.isItalic()] : ['', 1, -1, -1, 0, 0, false, false, false, false]);
    }
    cells.push(row);
  }
  return { cols: terminal.cols, rows: terminal.rows, lines, cells,
    cursor: [buffer.cursorX, buffer.cursorY], buffer: buffer.type,
    modes: { ...terminal.modes, sgrMouse } };
}

create(120, 40);
for await (const line of readline.createInterface({ input: process.stdin })) {
  try {
    const request = JSON.parse(line);
    replies = [];
    if (request.op === 'reset') create(request.cols, request.rows);
    else if (request.op === 'resize') terminal.resize(request.cols, request.rows);
    else if (request.op === 'feed') {
      await new Promise(resolve => terminal.write(Buffer.from(request.data, 'base64'), resolve));
    } else if (request.op !== 'snapshot') throw new Error('unknown operation');
    const result = { replies };
    if (request.op === 'snapshot') result.screen = snapshot();
    process.stdout.write(`${JSON.stringify(result)}\n`);
  } catch (error) {
    process.stdout.write(`${JSON.stringify({ error: String(error) })}\n`);
  }
}
terminal.dispose();
