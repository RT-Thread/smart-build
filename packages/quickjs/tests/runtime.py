"""Serial-console runtime checks for the QuickJS interpreter."""


def expressions_and_json(shell):
    shell.command("test -x /usr/bin/qjs")
    shell.command("qjs -e 'if (6 * 7 !== 42) throw Error(\"arithmetic\")'")
    shell.command(
        "qjs -e 'let a=JSON.parse(JSON.stringify({a:[1,2,3]})); "
        "if(a.a.reduce((x,y)=>x+y,0)!==6) throw Error(\"json\")'"
    )
    shell.command("qjs -e 'if (2n ** 64n !== 18446744073709551616n) throw Error(\"bigint\")'")


def promises(shell):
    output = shell.command(
        "qjs -e 'Promise.resolve(21).then(x=>{if(x*2!==42) throw Error(\"promise\"); "
        "console.log(\"QJS_PROMISE_READY\")})'"
    )
    if "QJS_PROMISE_READY" not in output.splitlines():
        raise AssertionError(f"QuickJS promise callback did not run: {output[-300:]!r}")


def modules_and_files(shell):
    shell.command("mkdir -p /tmp/sbuild-quickjs")
    try:
        shell.command("printf 'export const answer = 42;\\n' > /tmp/sbuild-quickjs/value.mjs")
        shell.command(
            "printf '%s\\n' 'import {answer} from \"./value.mjs\";' "
            "'import * as std from \"std\";' "
            "'if(answer!==42) throw Error(\"module\");' "
            "'let f=std.open(\"/tmp/sbuild-quickjs/result\",\"w\");' "
            "'if(!f) throw Error(\"open\"); f.puts(\"QJS_FILE_READY\\n\"); f.close();' "
            "> /tmp/sbuild-quickjs/main.mjs"
        )
        shell.command("qjs -m /tmp/sbuild-quickjs/main.mjs")
        shell.command("grep -qx QJS_FILE_READY /tmp/sbuild-quickjs/result")
        shell.command(
            "qjs --std -e 'let s=std.loadFile(\"/tmp/sbuild-quickjs/result\"); "
            "if(s!==\"QJS_FILE_READY\\n\") throw Error(\"read\")'"
        )
    finally:
        if shell.at_prompt:
            shell.command("rm -rf /tmp/sbuild-quickjs")


def exception_status(shell):
    shell.command("mkdir -p /tmp/sbuild-quickjs-errors")
    try:
        shell.command(
            "if qjs -e 'throw Error(\"SBUILD_EXPECTED_ERROR\")' "
            "> /tmp/sbuild-quickjs-errors/error 2>&1; then false; "
            "else grep -q 'Error: SBUILD_EXPECTED_ERROR' /tmp/sbuild-quickjs-errors/error; fi"
        )
        shell.command(
            "if qjs -e 'let =' > /tmp/sbuild-quickjs-errors/syntax 2>&1; then false; "
            "else grep -q SyntaxError /tmp/sbuild-quickjs-errors/syntax; fi"
        )
        shell.command("qjs -e 'if (40+2!==42) throw Error(\"recovery\")'")
    finally:
        if shell.at_prompt:
            shell.command("rm -rf /tmp/sbuild-quickjs-errors")


CASES = (
    ("expressions-and-json", expressions_and_json),
    ("promises", promises),
    ("modules-and-files", modules_and_files),
    ("exception-status", exception_status),
)
