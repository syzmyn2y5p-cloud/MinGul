"""과거 버전의 요청도 외부로 전달하지 않는다."""
def query(store,payload):
    from . import work_assistant, local_assist
    if not isinstance(payload,dict) or payload.get('model') and payload['model'] not in local_assist.LOCAL_MODELS:
        raise ValueError('이 PC의 로컬 모델만 사용할 수 있습니다.')
    return work_assistant.query(store,payload)
