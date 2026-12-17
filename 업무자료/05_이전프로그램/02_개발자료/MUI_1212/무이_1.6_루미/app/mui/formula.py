"""Small Excel formula evaluator used only to store display values after writing.

Excel recalculates the workbook on open (fullCalcOnLoad).  This evaluator lets the
saved file show the same numbers in viewers, previews and checks before that.
Unsupported constructs raise Unsupported; the caller then leaves the cell without
a cached value instead of keeping a stale one.
"""
import math
import re
from decimal import Decimal, ROUND_HALF_UP


class Unsupported(Exception):
    pass


class XLError:
    def __init__(self, code):
        self.code = code

    def __repr__(self):
        return self.code

    def __eq__(self, other):
        return isinstance(other, XLError) and other.code == self.code

    def __hash__(self):
        return hash(self.code)


NA = XLError('#N/A')
DIV0 = XLError('#DIV/0!')
VALUE = XLError('#VALUE!')
REF = XLError('#REF!')


class ErrorSignal(Exception):
    def __init__(self, err):
        self.err = err


# ---------------------------------------------------------------- references
COL_RE = re.compile(r'^\$?([A-Z]{1,3})\$?(\d+)$')


def col_to_num(col):
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def num_to_col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = COL_RE.match(ref.replace('$', '') if False else ref)
    if not m:
        raise Unsupported('ref ' + ref)
    return int(m.group(2)), col_to_num(m.group(1))


# ---------------------------------------------------------------- tokenizer
TOKEN_RE = re.compile(r"""
 (?P<ws>\s+)
|(?P<string>"(?:[^"]|"")*")
|(?P<ext>\[\d+\])
|(?P<sheetref>(?:'(?:[^']|'')+'|[A-Za-z0-9_ㄱ-힣\.]+)!)
|(?P<error>\#(?:N/A|DIV/0!|VALUE!|REF!|NAME\?|NUM!|NULL!))
|(?P<cellrange>\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?(?![A-Za-z0-9_(]))
|(?P<number>\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?|\.\d+)
|(?P<func>[A-Za-z_][A-Za-z0-9_\.]*(?=\())
|(?P<bool>TRUE|FALSE)(?![A-Za-z0-9_(])
|(?P<name>[A-Za-z_ㄱ-힣][A-Za-z0-9_\.ㄱ-힣]*)
|(?P<op><>|<=|>=|[-+*/^&=<>%(),:;{}])
""", re.X)


def tokenize(text):
    pos = 0
    out = []
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m:
            raise Unsupported('token at ' + text[pos:pos + 10])
        pos = m.end()
        kind = m.lastgroup
        if kind == 'ws':
            continue
        out.append((kind, m.group(kind)))
    return out


# ---------------------------------------------------------------- parser
class Parser:
    PREC = {'=': 1, '<>': 1, '<': 1, '>': 1, '<=': 1, '>=': 1, '&': 2, '+': 3, '-': 3, '*': 4, '/': 4, '^': 5}

    def __init__(self, tokens):
        self.t = tokens
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expect(self, val):
        k, v = self.take()
        if v != val:
            raise Unsupported('expected ' + val)

    def parse(self):
        node = self.expr(0)
        if self.i != len(self.t):
            raise Unsupported('trailing tokens')
        return node

    def expr(self, minp):
        left = self.unary()
        while True:
            k, v = self.peek()
            if k == 'op' and v == '%':
                self.take()
                left = ('pct', left)
                continue
            if k != 'op' or v not in self.PREC or self.PREC[v] < minp:
                break
            self.take()
            p = self.PREC[v]
            right = self.expr(p + (0 if v == '^' else 1))
            left = ('bin', v, left, right)
        return left

    def unary(self):
        k, v = self.peek()
        if k == 'op' and v in '+-':
            self.take()
            return ('neg', self.unary()) if v == '-' else self.unary()
        return self.primary()

    def primary(self):
        k, v = self.take()
        if k == 'number':
            return ('num', float(v))
        if k == 'string':
            return ('str', v[1:-1].replace('""', '"'))
        if k == 'bool':
            return ('bool', v == 'TRUE')
        if k == 'error':
            return ('err', XLError(v))
        if k == 'ext':
            raise Unsupported('external reference')
        if k == 'sheetref':
            sheet = v[:-1]
            if sheet.startswith("'"):
                sheet = sheet[1:-1].replace("''", "'")
            k2, v2 = self.take()
            if k2 != 'cellrange':
                raise Unsupported('sheet ref')
            return ('ref', sheet, v2.replace('$', ''))
        if k == 'cellrange':
            return ('ref', None, v.replace('$', ''))
        if k == 'func':
            name = v.upper()
            if name.startswith('_XLFN.'):
                name = name[6:]
            self.expect('(')
            args = []
            if self.peek()[1] != ')':
                while True:
                    if self.peek()[1] in (',', ')'):
                        args.append(('missing',))
                    else:
                        args.append(self.expr(0))
                    k2, v2 = self.take()
                    if v2 == ')':
                        break
                    if v2 != ',':
                        raise Unsupported('arg sep')
            else:
                self.take()
            return ('call', name, args)
        if k == 'op' and v == '(':
            node = self.expr(0)
            self.expect(')')
            return node
        if k == 'name':
            raise Unsupported('defined name ' + v)
        raise Unsupported('primary %s %s' % (k, v))


_PARSE_CACHE = {}


def parse(formula):
    if formula not in _PARSE_CACHE:
        _PARSE_CACHE[formula] = Parser(tokenize(formula)).parse()
    return _PARSE_CACHE[formula]


# ---------------------------------------------------------------- shifting
def shift_formula(formula, drow, dcol):
    """Translate relative references, as Excel does for shared formulas."""
    if not drow and not dcol:
        return formula
    out = []
    pos = 0
    for m in re.finditer(r'"(?:[^"]|"")*"|(\$?)([A-Z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(])', formula):
        if m.group(0).startswith('"'):
            continue
        prev = formula[m.start() - 1] if m.start() else ''
        if prev.isalpha() or prev == '_' or prev.isdigit():
            continue
        c_abs, col, r_abs, row = m.group(1), m.group(2), m.group(3), int(m.group(4))
        c = col_to_num(col)
        if not c_abs:
            c += dcol
        if not r_abs:
            row += drow
        out.append(formula[pos:m.start()])
        out.append('%s%s%s%d' % (c_abs, num_to_col(max(c, 1)), r_abs, max(row, 1)))
        pos = m.end()
    out.append(formula[pos:])
    return ''.join(out)


# ---------------------------------------------------------------- evaluation helpers
def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def to_num(v):
    if isinstance(v, XLError):
        raise ErrorSignal(v)
    if v is None or v == '':
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if is_num(v):
        return float(v)
    try:
        return float(str(v).replace(',', ''))
    except ValueError:
        raise ErrorSignal(VALUE)


def to_str(v):
    if isinstance(v, XLError):
        raise ErrorSignal(v)
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if is_num(v):
        f = float(v)
        if f == int(f) and abs(f) < 1e15:
            return str(int(f))
        return repr(f)
    return str(v)


def to_bool(v):
    if isinstance(v, XLError):
        raise ErrorSignal(v)
    if isinstance(v, bool):
        return v
    if v is None or v == '':
        return False
    if is_num(v):
        return v != 0
    if str(v).upper() in ('TRUE', 'FALSE'):
        return str(v).upper() == 'TRUE'
    raise ErrorSignal(VALUE)


def xl_round(x, digits):
    q = Decimal(1).scaleb(-int(digits))
    return float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))


def compare(a, b, op):
    def norm(v):
        if v is None:
            return (0, 0.0)
        if isinstance(v, bool):
            return (2, v)
        if is_num(v):
            return (0, float(v))
        return (1, str(v).upper())
    if a is None and isinstance(b, str):
        a = ''
    if b is None and isinstance(a, str):
        b = ''
    if isinstance(a, str) and isinstance(b, str):
        x, y = (1, a.upper()), (1, b.upper())
    else:
        x, y = norm(a), norm(b)
    if op == '=':
        return x == y
    if op == '<>':
        return x != y
    if x[0] != y[0]:
        res = x[0] < y[0]
        return res if op in ('<', '<=') else not res
    return {'<': x < y, '>': x > y, '<=': x <= y, '>=': x >= y}[op]


class Range:
    """A rectangular block whose cells are evaluated on demand."""

    def __init__(self, ctx, sheet, r1, c1, r2, c2):
        self.ctx, self.sheet = ctx, sheet
        self.r1, self.c1, self.r2, self.c2 = min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)

    def cell(self, r, c):
        return self.ctx.value(self.sheet, r, c)

    def rows(self):
        for r in range(self.r1, self.r2 + 1):
            yield [self.cell(r, c) for c in range(self.c1, self.c2 + 1)]

    def values(self):
        for row in self.rows():
            yield from row

    @property
    def height(self):
        return self.r2 - self.r1 + 1

    @property
    def width(self):
        return self.c2 - self.c1 + 1

    def single(self):
        if self.height == 1 and self.width == 1:
            return self.cell(self.r1, self.c1)
        raise ErrorSignal(VALUE)


def deref(v):
    return v.single() if isinstance(v, Range) else v


def flat(args):
    for a in args:
        if isinstance(a, Range):
            for v in a.values():
                yield v, True
        else:
            yield a, False


def criteria_match(value, crit):
    if isinstance(crit, str):
        m = re.match(r'^(<=|>=|<>|=|<|>)?(.*)$', crit, re.S)
        op, rest = m.group(1) or '=', m.group(2)
        try:
            target = float(rest)
        except ValueError:
            target = rest
        if isinstance(target, str):
            if op in ('=', '<>'):
                pat = '^' + re.escape(target.upper()).replace(r'\*', '.*').replace(r'\?', '.') + '$'
                ok = isinstance(value, str) and re.match(pat, value.upper()) is not None
                if target == '':
                    ok = value is None or value == ''
                return ok if op == '=' else not ok
            return compare(value, target, op) if isinstance(value, str) else False
        if not is_num(value):
            return op == '<>'
        return compare(float(value), target, op)
    if crit is None:
        return value is None or value == ''
    if is_num(crit):
        return is_num(value) and float(value) == float(crit)
    return value == crit


class Context:
    """Evaluate cells through a workbook adapter with get_cell(sheet,r,c)->(value, formula)."""

    def __init__(self, book):
        self.book = book
        self.memo = {}
        self.stack = set()

    def value(self, sheet, r, c):
        key = (sheet, r, c)
        if key in self.memo:
            return self.memo[key]
        val, formula = self.book.get_cell(sheet, r, c)
        if formula is None:
            self.memo[key] = val
            return val
        if key in self.stack:
            raise Unsupported('circular')
        self.stack.add(key)
        try:
            res = self.eval_formula(formula, sheet)
        finally:
            self.stack.discard(key)
        self.memo[key] = res
        return res

    def eval_formula(self, formula, sheet):
        node = parse(formula)
        try:
            res = deref(self.ev(node, sheet))
        except ErrorSignal as e:
            res = e.err
        if res is None:
            res = 0.0
        return res

    # ------------------------------------------------------------ nodes
    def ev(self, node, sheet):
        kind = node[0]
        if kind in ('num', 'str', 'bool', 'err'):
            return node[1]
        if kind == 'missing':
            return None
        if kind == 'ref':
            sh = node[1] or sheet
            ref = node[2]
            if not self.book.has_sheet(sh):
                raise ErrorSignal(REF)
            if ':' in ref:
                a, b = ref.split(':')
                r1, c1 = split_ref(a)
                r2, c2 = split_ref(b)
            else:
                r1, c1 = split_ref(ref)
                r2, c2 = r1, c1
            return Range(self, sh, r1, c1, r2, c2)
        if kind == 'neg':
            return -to_num(deref(self.ev(node[1], sheet)))
        if kind == 'pct':
            return to_num(deref(self.ev(node[1], sheet))) / 100.0
        if kind == 'bin':
            op = node[1]
            a = deref(self.ev(node[2], sheet))
            b = deref(self.ev(node[3], sheet))
            if isinstance(a, XLError):
                raise ErrorSignal(a)
            if isinstance(b, XLError):
                raise ErrorSignal(b)
            if op == '&':
                return to_str(a) + to_str(b)
            if op in ('=', '<>', '<', '>', '<=', '>='):
                return compare(a, b, op)
            x, y = to_num(a), to_num(b)
            if op == '+':
                return x + y
            if op == '-':
                return x - y
            if op == '*':
                return x * y
            if op == '/':
                if y == 0:
                    raise ErrorSignal(DIV0)
                return x / y
            if op == '^':
                return x ** y
        if kind == 'call':
            fn = getattr(self, 'f_' + node[1].replace('.', '_'), None)
            if fn is None:
                raise Unsupported('function ' + node[1])
            return fn(node[2], sheet)
        raise Unsupported(kind)

    def args(self, nodes, sheet):
        return [self.ev(n, sheet) for n in nodes]

    # ------------------------------------------------------------ functions
    def f_SUM(self, nodes, sheet):
        total = 0.0
        for v, from_range in flat(self.args(nodes, sheet)):
            if isinstance(v, XLError):
                raise ErrorSignal(v)
            if from_range:
                if is_num(v):
                    total += v
            else:
                total += to_num(v)
        return total

    def _nums(self, nodes, sheet):
        out = []
        for v, from_range in flat(self.args(nodes, sheet)):
            if isinstance(v, XLError):
                raise ErrorSignal(v)
            if is_num(v):
                out.append(float(v))
            elif not from_range and v is not None:
                out.append(to_num(v))
        return out

    def f_MIN(self, nodes, sheet):
        n = self._nums(nodes, sheet)
        return min(n) if n else 0.0

    def f_MAX(self, nodes, sheet):
        n = self._nums(nodes, sheet)
        return max(n) if n else 0.0

    def f_AVERAGE(self, nodes, sheet):
        n = self._nums(nodes, sheet)
        if not n:
            raise ErrorSignal(DIV0)
        return sum(n) / len(n)

    def f_COUNT(self, nodes, sheet):
        return float(sum(1 for v, _ in flat(self.args(nodes, sheet)) if is_num(v)))

    def f_COUNTA(self, nodes, sheet):
        return float(sum(1 for v, _ in flat(self.args(nodes, sheet)) if v not in (None, '')))

    def f_ROUND(self, nodes, sheet):
        a = self.args(nodes, sheet)
        return xl_round(to_num(deref(a[0])), to_num(deref(a[1])) if len(a) > 1 else 0)

    def f_ROUNDUP(self, nodes, sheet):
        a = self.args(nodes, sheet)
        x, d = to_num(deref(a[0])), int(to_num(deref(a[1])))
        f = 10 ** d
        return math.copysign(math.ceil(abs(x) * f - 1e-9) / f, x)

    def f_ROUNDDOWN(self, nodes, sheet):
        a = self.args(nodes, sheet)
        x, d = to_num(deref(a[0])), int(to_num(deref(a[1])))
        f = 10 ** d
        return math.copysign(math.floor(abs(x) * f + 1e-9) / f, x)

    def f_INT(self, nodes, sheet):
        return float(math.floor(to_num(deref(self.ev(nodes[0], sheet)))))

    def f_ABS(self, nodes, sheet):
        return abs(to_num(deref(self.ev(nodes[0], sheet))))

    def f_EVEN(self, nodes, sheet):
        x = to_num(deref(self.ev(nodes[0], sheet)))
        n = math.ceil(abs(x))
        if n % 2:
            n += 1
        return math.copysign(n, x)

    def f_TRUE(self, nodes, sheet):
        return True

    def f_FALSE(self, nodes, sheet):
        return False

    def f_IF(self, nodes, sheet):
        cond = to_bool(deref(self.ev(nodes[0], sheet)))
        if cond:
            return self.ev(nodes[1], sheet) if len(nodes) > 1 else True
        if len(nodes) > 2:
            return self.ev(nodes[2], sheet)
        return False

    def f_IFERROR(self, nodes, sheet):
        try:
            v = deref(self.ev(nodes[0], sheet))
        except ErrorSignal:
            return self.ev(nodes[1], sheet)
        if isinstance(v, XLError):
            return self.ev(nodes[1], sheet)
        return v

    def f_ISERROR(self, nodes, sheet):
        try:
            v = self.ev(nodes[0], sheet)
            v = deref(v) if isinstance(v, Range) and v.height == 1 and v.width == 1 else v
        except ErrorSignal:
            return True
        return isinstance(v, XLError)

    def f_ISBLANK(self, nodes, sheet):
        v = deref(self.ev(nodes[0], sheet))
        return v is None

    def f_ISNUMBER(self, nodes, sheet):
        try:
            v = deref(self.ev(nodes[0], sheet))
        except ErrorSignal:
            return False
        return is_num(v)

    def f_AND(self, nodes, sheet):
        return all(to_bool(v) for v, _ in flat(self.args(nodes, sheet)) if v is not None)

    def f_OR(self, nodes, sheet):
        return any(to_bool(v) for v, _ in flat(self.args(nodes, sheet)) if v is not None)

    def f_NOT(self, nodes, sheet):
        return not to_bool(deref(self.ev(nodes[0], sheet)))

    def f_LEFT(self, nodes, sheet):
        a = self.args(nodes, sheet)
        n = int(to_num(deref(a[1]))) if len(a) > 1 else 1
        return to_str(deref(a[0]))[:n]

    def f_RIGHT(self, nodes, sheet):
        a = self.args(nodes, sheet)
        n = int(to_num(deref(a[1]))) if len(a) > 1 else 1
        s = to_str(deref(a[0]))
        return s[-n:] if n else ''

    def f_MID(self, nodes, sheet):
        a = self.args(nodes, sheet)
        s = to_str(deref(a[0]))
        start, n = int(to_num(deref(a[1]))), int(to_num(deref(a[2])))
        return s[start - 1:start - 1 + n]

    def f_LEN(self, nodes, sheet):
        return float(len(to_str(deref(self.ev(nodes[0], sheet)))))

    def f_TRIM(self, nodes, sheet):
        return ' '.join(to_str(deref(self.ev(nodes[0], sheet))).split())

    def f_SUMIF(self, nodes, sheet):
        a = self.args(nodes, sheet)
        rng, crit = a[0], deref(a[1])
        sumrng = a[2] if len(a) > 2 else rng
        if not isinstance(rng, Range) or not isinstance(sumrng, Range):
            raise Unsupported('SUMIF range')
        total = 0.0
        for i in range(rng.height):
            for j in range(rng.width):
                v = rng.cell(rng.r1 + i, rng.c1 + j)
                if criteria_match(v, crit):
                    s = sumrng.cell(sumrng.r1 + i, sumrng.c1 + j)
                    if is_num(s):
                        total += s
                    elif isinstance(s, XLError):
                        raise ErrorSignal(s)
        return total

    def f_COUNTIF(self, nodes, sheet):
        a = self.args(nodes, sheet)
        rng, crit = a[0], deref(a[1])
        return float(sum(1 for v in rng.values() if criteria_match(v, crit)))

    def f_INDEX(self, nodes, sheet):
        a = self.args(nodes, sheet)
        rng = a[0]
        r = int(to_num(deref(a[1]))) if len(a) > 1 and a[1] is not None else 1
        c = int(to_num(deref(a[2]))) if len(a) > 2 and a[2] is not None else 1
        if rng.height == 1 and len(a) == 2:
            r, c = 1, r
        if r < 1 or c < 1 or r > rng.height or c > rng.width:
            raise ErrorSignal(REF)
        return Range(self, rng.sheet, rng.r1 + r - 1, rng.c1 + c - 1, rng.r1 + r - 1, rng.c1 + c - 1)

    def f_MATCH(self, nodes, sheet):
        a = self.args(nodes, sheet)
        target, rng = deref(a[0]), a[1]
        mode = int(to_num(deref(a[2]))) if len(a) > 2 else 1
        vals = list(rng.values())
        if mode == 0:
            for i, v in enumerate(vals):
                if compare(v, target, '=') if v is not None else False:
                    return float(i + 1)
            raise ErrorSignal(NA)
        best = None
        for i, v in enumerate(vals):
            if v is None:
                continue
            if (mode == 1 and compare(v, target, '<=')) or (mode == -1 and compare(v, target, '>=')):
                best = i + 1
        if best is None:
            raise ErrorSignal(NA)
        return float(best)

    def f_VLOOKUP(self, nodes, sheet):
        a = self.args(nodes, sheet)
        target, rng, col = deref(a[0]), a[1], int(to_num(deref(a[2])))
        exact = len(a) > 3 and not to_bool(deref(a[3])) if len(a) > 3 and a[3] is not None else False
        if not isinstance(rng, Range):
            raise ErrorSignal(NA)
        found = None
        for r in range(rng.r1, rng.r2 + 1):
            v = rng.cell(r, rng.c1)
            if exact:
                if v is not None and compare(v, target, '='):
                    found = r
                    break
            elif v is not None and compare(v, target, '<='):
                found = r
        if found is None:
            raise ErrorSignal(NA)
        return rng.cell(found, rng.c1 + col - 1)

    def f_INDIRECT(self, nodes, sheet):
        text = to_str(deref(self.ev(nodes[0], sheet)))
        m = re.match(r"^(?:'((?:[^']|'')+)'|([^!]+))!(\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?)$", text)
        if m:
            sh = (m.group(1) or m.group(2)).replace("''", "'")
            ref = m.group(3).replace('$', '')
        elif COL_RE.match(text.replace('$', '')):
            sh, ref = sheet, text.replace('$', '')
        else:
            raise ErrorSignal(REF)
        if not self.book.has_sheet(sh):
            raise ErrorSignal(REF)
        return self.ev(('ref', sh, ref), sheet)

    def f_OFFSET(self, nodes, sheet):
        a = self.args(nodes, sheet)
        base = a[0]
        if not isinstance(base, Range):
            raise ErrorSignal(VALUE)
        dr, dc = int(to_num(deref(a[1]))), int(to_num(deref(a[2])))
        h = int(to_num(deref(a[3]))) if len(a) > 3 and a[3] is not None else base.height
        w = int(to_num(deref(a[4]))) if len(a) > 4 and a[4] is not None else base.width
        r1, c1 = base.r1 + dr, base.c1 + dc
        if r1 < 1 or c1 < 1:
            raise ErrorSignal(REF)
        return Range(self, base.sheet, r1, c1, r1 + h - 1, c1 + w - 1)

    def f_SUMPRODUCT(self, nodes, sheet):
        arrs = [list(r.values()) if isinstance(r, Range) else [r] for r in self.args(nodes, sheet)]
        total = 0.0
        for items in zip(*arrs):
            p = 1.0
            for v in items:
                p *= v if is_num(v) else 0.0
            total += p
        return total

    def f_TEXT(self, nodes, sheet):
        raise Unsupported('TEXT')
