"""只从当前及以往日线计算图表公式，缺值用 None 保留原日期位置。"""
import ast
import math
import operator
import re


_COLUMNS = {"O":1,"OPEN":1,"C":2,"CLOSE":2,"H":3,"HIGH":3,"L":4,"LOW":4}
_OPS = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
_FUNCTIONS = {"MA","EMA","HHV","LLV","REF"}
_LIMIT = 10**15


def _number(value):
    if type(value) in (int,float) and abs(value)<=_LIMIT:
        return float(value)
    return None


def _window(name, values, n):
    if name=="REF":
        return [None]*min(n,len(values))+values[:-n]
    result = [None]*len(values)
    consecutive = 0
    for i,value in enumerate(values):
        consecutive = consecutive+1 if value is not None else 0
        if consecutive<n:
            continue
        # EMA 首值及断档后的首值均由连续 n 个样本的均值确定。
        if name=="EMA" and consecutive>n and n>1:
            previous = result[i-1]
            result[i] = previous+(value-previous)*2/(n+1)
        else:
            part = values[i+1-n:i+1]
            if name=="HHV":
                result[i] = max(part)
            elif name=="LLV":
                result[i] = min(part)
            else:
                result[i] = math.fsum(part)/n
    return result


def evaluate(expression, rows):
    """按 [日期, 开, 收, 高, 低, 量] 输入顺序返回等长的数值列表，空样本仍检查公式。"""
    if not isinstance(expression,str) or not 1<=len(expression)<=120:
        raise ValueError("公式长度应为 1 至 120 个字符")
    if not re.fullmatch(r"[A-Za-z0-9.+*/(), \t-]+",expression):
        raise ValueError("公式含不支持的字符，请使用单行英文公式")
    source = expression.strip().upper()
    try:
        root = ast.parse(source,mode="eval").body
    except SyntaxError:
        raise ValueError("公式语法错误，请检查括号和运算符") from None
    if sum(1 for _ in ast.walk(root))>64:
        raise ValueError("公式过于复杂，请减少运算")

    # 语法树只用于识别允许的节点，函数名不参与 Python 名称查找。
    def series(node, depth=1):
        if depth>12:
            raise ValueError("公式嵌套不能超过 12 层")
        if isinstance(node,ast.Constant):
            value = _number(node.value)
            token = ast.get_source_segment(source,node)
            if value is None or not re.fullmatch(r"(?:\d+\.?\d*|\.\d+)(?:E[+-]?\d+)?",token):
                raise ValueError("请使用绝对值不超过 10¹⁵ 的十进制数")
            return [value]*len(rows)
        if isinstance(node,ast.Name) and node.id in _COLUMNS:
            column = _COLUMNS[node.id]
            return [_number(row[column]) if len(row)>column else None for row in rows]
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            values = series(node.operand,depth+1)
            if isinstance(node.op,ast.USub):
                return [-v if v is not None else None for v in values]
            return values
        if isinstance(node,ast.BinOp) and type(node.op) in _OPS:
            operation = _OPS[type(node.op)]
            left = series(node.left,depth+1)
            right = series(node.right,depth+1)
            return [None if a is None or b is None or (b==0 and isinstance(node.op,ast.Div))
                    else _number(operation(a,b)) for a,b in zip(left,right)]
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in _FUNCTIONS:
            if len(node.args)!=2 or node.keywords:
                raise ValueError("函数需要表达式和周期两个参数")
            part,period = node.args
            if (not isinstance(period,ast.Constant) or type(period.value) is not int
                    or not 1<=period.value<=180 or not ast.get_source_segment(source,period).isdigit()):
                raise ValueError("周期请填写 1 至 180 的正整数")
            return _window(node.func.id,series(part,depth+1),period.value)
        raise ValueError("公式仅支持开高低收、四则运算和 MA、EMA、HHV、LLV、REF")

    return series(root)
