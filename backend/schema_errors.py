"""Constraint-first diagnostics, never long reprs of user/model payloads."""


def concise(error):
    rule=error.validator;limit=error.validator_value;value=error.instance
    if rule in ('maxItems','minItems'):
        return f"{'最多' if rule=='maxItems' else '至少'} {limit} 项，实际 {len(value)} 项。"+('请拆成多批提交。' if rule=='maxItems' else '')
    if rule in ('maxLength','minLength'):
        return f"文字{'最多' if rule=='maxLength' else '至少'} {limit} 字符，实际 {len(value)} 字符。"
    if rule=='required':return error.message  # This rule names one missing key, never echoes payloads.
    if rule=='enum':return '允许值：'+', '.join(str(x) for x in limit)
    if rule=='type':return f'需要 {limit} 类型，实际为 {type(value).__name__}'
    if rule in ('minimum','maximum','exclusiveMinimum','exclusiveMaximum'):return f'数值须满足 {rule}={limit}'
    if rule=='additionalProperties':return '包含未声明字段；允许字段：'+', '.join(error.schema.get('properties',{}))
    return f'不满足 {rule} 约束，请按工具 schema 核对。'
