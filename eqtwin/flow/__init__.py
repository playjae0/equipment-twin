"""도구형 LLM 워크플로우 flow-1.0 (문서 08).

S0 index(번호 체계) → S1 regions(영역 분할) → S2 plan(해석 계획, LLM은 번호만) → S3 bind(치수 결합)
→ S4 shapes(형상 생성) → S5 verify(V1~V5) → S6 수정 → S7 보고. 실행은 run.py.
"""
FLOW_VERSION = "flow-1.0"
