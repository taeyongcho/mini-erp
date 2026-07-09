import io
import re
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
from routers.auth import get_company_id

router = APIRouter(prefix="/api/ocr", tags=["ocr"])


def _after_label(text, labels):
    """라벨이 포함된 줄에서 라벨 뒤 값을 추출"""
    for line in text.splitlines():
        for lab in labels:
            if lab in line:
                v = line.split(lab, 1)[1]
                v = re.sub(r"^[\s:：)\]\.]+", "", v).strip()
                if v:
                    return v
    return ""


def _extract(text):
    fields = {"name": "", "ceo": "", "biz_no": "", "addr": "", "biz_type": "", "biz_item": ""}
    m = re.search(r"\d{3}\s*-\s*\d{2}\s*-\s*\d{5}", text)
    if m:
        fields["biz_no"] = re.sub(r"\s", "", m.group())
    fields["name"] = _after_label(text, ["법인명", "상호", "상 호"])
    fields["ceo"] = _after_label(text, ["대표자", "성명", "성 명", "대 표 자"])
    fields["addr"] = _after_label(text, ["사업장 소재지", "사업장소재지", "소재지", "본점소재지"])
    fields["biz_type"] = _after_label(text, ["업태"])
    fields["biz_item"] = _after_label(text, ["종목"])
    return fields


@router.post("/biz-license")
async def biz_license(file: UploadFile = File(...), company_id: int = Depends(get_company_id)):
    try:
        import pytesseract
        from PIL import Image
    except Exception:
        raise HTTPException(500, "OCR 모듈이 설치되지 않았습니다")

    content = await file.read()
    fname = (file.filename or "").lower()
    try:
        if fname.endswith(".pdf"):
            from pdf2image import convert_from_bytes
            images = convert_from_bytes(content)
        else:
            images = [Image.open(io.BytesIO(content))]
    except Exception as e:
        raise HTTPException(400, f"파일을 읽을 수 없습니다: {e}")

    text = ""
    try:
        for img in images:
            text += pytesseract.image_to_string(img, lang="kor+eng") + "\n"
    except Exception as e:
        raise HTTPException(500, f"OCR 처리 실패: {e}")

    fields = _extract(text)
    if not any(fields.values()):
        raise HTTPException(422, "사업자등록증 정보를 인식하지 못했습니다. 직접 입력하세요")
    return {"fields": fields, "raw_text": text[:2000]}
