import copy
import sys

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

SRC, OUT = sys.argv[1], sys.argv[2]
prs = Presentation(SRC)
T = {i: prs.slides[i - 1] for i in range(1, len(prs.slides) + 1)}
N_ORIG = len(prs.slides)

DK, OR, CR = RGBColor(0x2E, 0x3C, 0x36), RGBColor(0xFF, 0xA4, 0x6F), RGBColor(0xFF, 0xEC, 0xE1)
MUTED = RGBColor(0xB9, 0xC4, 0xBE)
PANEL = RGBColor(0x3B, 0x4C, 0x45)
TF, BF = "Paytone One", "Josefin Sans"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


# ---------------------------------------------------------------- structure
def dup(src):
    new = prs.slides.add_slide(src.slide_layout)
    for ph in list(new.placeholders):
        ph._element.getparent().remove(ph._element)
    rmap = {}
    for rId, rel in src.part.rels.items():
        if rel.reltype.endswith("/image"):
            rmap[rId] = new.part.relate_to(rel._target, rel.reltype)
    bg = src._element.cSld.find(qn("p:bg"))
    if bg is not None:
        bg = copy.deepcopy(bg)
        for node in bg.iter():
            k = "{%s}embed" % R_NS
            if node.get(k) in rmap:
                node.set(k, rmap[node.get(k)])
        new._element.cSld.insert(0, bg)
    for el in src.shapes._spTree.iterchildren():
        if el.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            continue
        e = copy.deepcopy(el)
        for node in e.iter():
            for a in ("embed", "link", "id"):
                k = "{%s}%s" % (R_NS, a)
                v = node.get(k)
                if v in rmap:
                    node.set(k, rmap[v])
        new.shapes._spTree.append(e)
    return new


def find(slide, sid):
    def walk(shs):
        for sh in shs:
            if sh.shape_id == sid:
                return sh
            if sh.shape_type == 6:
                r = walk(sh.shapes)
                if r is not None:
                    return r
    r = walk(slide.shapes)
    assert r is not None, sid
    return r


def drop(slide, *ids):
    for i in ids:
        el = find(slide, i)._element
        el.getparent().remove(el)


def set_lines(shape, lines):
    """Replace text, keeping the first run's look on every line."""
    txBody = shape.text_frame._txBody
    ps = txBody.findall(qn("a:p"))
    tmpl_p = next((p for p in ps if p.find(qn("a:r")) is not None), ps[0])
    tmpl_r = tmpl_p.find(qn("a:r"))
    for p in ps:
        txBody.remove(p)
    for line in lines:
        p = copy.deepcopy(tmpl_p)
        for ch in list(p):
            if ch.tag != qn("a:pPr"):
                p.remove(ch)
        r = copy.deepcopy(tmpl_r)
        r.find(qn("a:t")).text = line
        p.append(r)
        txBody.append(p)


def set_runs(shape, texts):
    runs = [r for p in shape.text_frame.paragraphs for r in p.runs]
    for r, t in zip(runs, texts):
        r.text = t


def notes(slide, text):
    slide.notes_slide.notes_text_frame.text = text


# ---------------------------------------------------------------- drawing
def tb(slide, x, y, w, h, paras, size=26, color=CR, font=BF, bold=False, align=PP_ALIGN.LEFT,
       anchor=MSO_ANCHOR.TOP, strike=False, space_after=0, name=None):
    """paras: str | list of str | list of list-of-(text, overrides)."""
    s = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
    if name:
        s.name = name
    tf = s.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    if isinstance(paras, str):
        paras = [paras]
    for i, para in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        if space_after:
            p.space_after = Pt(space_after)
        runs = [(para, {})] if isinstance(para, str) else para
        for text, ov in runs:
            r = p.add_run()
            r.text = text
            f = r.font
            f.size = Pt(ov.get("size", size))
            f.name = ov.get("font", font)
            f.bold = ov.get("bold", bold)
            f.color.rgb = ov.get("color", color)
            if ov.get("strike", strike):
                r._r.get_or_add_rPr().set("strike", "sngStrike")
    return s


def bullets(slide, x, y, w, h, items, size=26, color=CR, bullet_color=OR, gap=10):
    s = tb(slide, x, y, w, h, items, size=size, color=color, space_after=gap)
    for p in s.text_frame.paragraphs:
        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(Pt(size * 1.1)))
        pPr.set("indent", str(-Pt(size * 1.1)))
        buClr = etree.SubElement(pPr, qn("a:buClr"))
        etree.SubElement(buClr, qn("a:srgbClr")).set("val", str(bullet_color))
        etree.SubElement(pPr, qn("a:buFont")).set("typeface", "Arial")
        etree.SubElement(pPr, qn("a:buChar")).set("char", "•")
    return s


def box(slide, x, y, w, h, fill=OR, shape=MSO_SHAPE.RECTANGLE, line=None):
    s = slide.shapes.add_shape(shape, Pt(x), Pt(y), Pt(w), Pt(h))
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(2)
    s.shadow.inherit = False
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = 0.06
    return s


def arrow(slide, x1, y1, x2, y2, color=OR):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Pt(x1), Pt(y1), Pt(x2), Pt(y2))
    c.line.color.rgb = color
    c.line.width = Pt(3)
    ln = c.line._get_or_add_ln()
    etree.SubElement(ln, qn("a:tailEnd")).set("type", "triangle")
    return c


# ---------------------------------------------------------------- slide kinds
page = [0]


def numbered(slide):
    page[0] += 1
    for sh in slide.shapes:
        if sh.has_text_frame and sh.text_frame.text.strip().lower().startswith("page"):
            set_runs(sh, [f"Page {page[0]}"] + [""] * 5)
            for p in sh.text_frame.paragraphs:
                for r in p.runs:
                    r.font.color.rgb = CR
    return slide


def content(title, sub=None):
    s = dup(T[11])
    drop(s, 239)
    set_lines(find(s, 236), [title])
    if sub:
        tb(s, 81, 170, 1238, 40, sub.upper(), size=24, color=CR)
    return numbered(s)


def divider(title, sub):
    s = dup(T[4])
    set_lines(find(s, 133), [title])
    if len(title) > 16:
        for r in find(s, 133).text_frame.paragraphs[0].runs:
            r.font.size = Pt(66)
    set_lines(find(s, 134), [sub])
    return numbered(s)


def stat(title, sub, big, caption):
    s = dup(T[15])
    set_lines(find(s, 297), [title])
    set_lines(find(s, 298), [sub])
    set_lines(find(s, 300), [big])
    set_lines(find(s, 301), [caption])
    return numbered(s)


def metric_card(s, x, y, w, metrics):
    h = 200 * len(metrics) + 40
    box(s, x, y, w, h, OR, MSO_SHAPE.ROUNDED_RECTANGLE)
    cy = y + 30
    for lbl, before, after in metrics:
        tb(s, x + 40, cy + 10, w - 80, 34, lbl, size=24, color=DK, bold=True)
        tb(s, x + 40, cy + 52, w - 80, 120,
           [[(before, {"strike": True, "size": 32}), ("   →   ", {"size": 32}),
             (after, {"font": TF, "size": 64 if len(before + after) <= 13 else 50})]],
           color=DK, anchor=MSO_ANCHOR.MIDDLE)
        cy += 200


def idea(title, sub, problem, how, metrics, src=None, note=None):
    s = content(title, sub)
    tb(s, 81, 240, 700, 34, "VẤN ĐỀ", size=26, color=OR, bold=True)
    tb(s, 81, 280, 700, 140, problem, size=26)
    tb(s, 81, 430, 700, 34, "CÁCH LÀM", size=26, color=OR, bold=True)
    bullets(s, 81, 470, 700, 250, how, size=26)
    metric_card(s, 830, 240, 530, metrics)
    text = " ".join(t for t in (note, src + "." if src else None) if t)
    if text:
        notes(s, text)
    return s


def table(s, x, y, w, rows, widths, size=20, row_h=40, highlight_col=None, right_from=2):
    shp = s.shapes.add_table(len(rows), len(rows[0]), Pt(x), Pt(y), Pt(w), Pt(row_h * len(rows)))
    tbl = shp.table
    tblPr = tbl._tbl.tblPr
    for k in ("bandRow", "firstRow"):
        tblPr.set(k, "0")
    sid = tblPr.find(qn("a:tableStyleId"))
    if sid is not None:
        sid.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # No Style, No Grid
    for j, wd in enumerate(widths):
        tbl.columns[j].width = Pt(wd)
    for i, row in enumerate(rows):
        tbl.rows[i].height = Pt(row_h)
        for j, val in enumerate(row):
            c = tbl.cell(i, j)
            c.fill.solid()
            c.fill.fore_color.rgb = OR if i == 0 else (PANEL if i % 2 else DK)
            c.margin_left = c.margin_right = Pt(10)
            c.margin_top = c.margin_bottom = Pt(4)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf = c.text_frame
            tf.text = ""
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.RIGHT if j >= right_from else PP_ALIGN.LEFT
            r = p.add_run()
            r.text = val
            r.font.size = Pt(size)
            r.font.name = BF
            r.font.bold = i == 0 or (highlight_col is not None and j == highlight_col)
            r.font.color.rgb = DK if i == 0 else (OR if j == highlight_col else CR)
    return shp



RED = RGBColor(0xE5, 0x39, 0x35)


def shot_slide(title, sub, images, legend, message, note=None):
    s = content(title, sub)
    h = 560
    w = h * 1344 / 2992
    x = 81
    for path in images:
        pic = s.shapes.add_picture(path, Pt(x), Pt(220), Pt(w), Pt(h))
        pic.line.color.rgb = PANEL
        pic.line.width = Pt(2)
        x += w + 24
    lx = x + 40
    lw = 1360 - lx
    y = 230
    for n, head, body in legend:
        c = box(s, lx, y, 46, 46, RED, MSO_SHAPE.OVAL)
        tb(s, lx, y, 46, 46, str(n), size=24, color=RGBColor(255, 255, 255), bold=True,
           align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        tb(s, lx + 66, y + 4, lw - 66, 36, head, size=26, color=OR, bold=True)
        tb(s, lx + 66, y + 44, lw - 66, 70, body, size=22)
        y += 128 if body else 70
    my = max(y + 10, 580)
    box(s, lx, my, lw, 150, PANEL, MSO_SHAPE.ROUNDED_RECTANGLE)
    tb(s, lx + 28, my + 16, lw - 56, 118, message, size=24, anchor=MSO_ANCHOR.MIDDLE)
    if note:
        notes(s, note)
    return s


# ================================================================== DECK
# 1. Cover
s = dup(T[1])
drop(s, 88)
set_lines(find(s, 95), ["BÁO CÁO BÀI TẬP LỚN", "MÔN: TỐI ƯU PHÁT TRIỂN PHẦN MỀM ỨNG DỤNG"])
for p in find(s, 95).text_frame.paragraphs:
    for r in p.runs:
        r.font.size = Pt(56)
set_lines(find(s, 96), ["Giáo viên hướng dẫn:", "[Tên giảng viên]"])
numbered(s)

# 2. Topic + members
s = dup(T[2])
set_runs(find(s, 106), ["ĐỀ TÀI: TỐI ƯU ỨNG DỤNG              ", "Bodify"])
set_lines(find(s, 108), ["App tập luyện và dinh dưỡng"])
set_runs(find(s, 109), ["Lê Anh Nhật", "Đỗ Tuấn Anh", "Trương Quang Hợp", "Nguyễn Quang Huy"])
for r in [r for p in find(s, 109).text_frame.paragraphs for r in p.runs]:
    r.font.name = BF
    r.font.size = Pt(30)
numbered(s)

# 3. Agenda
s = dup(T[3])
drop(s, 114, 119)
set_lines(find(s, 121), ["Tổng quan và cách đo", "Tối ưu trọn một request",
                         "Tối ưu cơ sở dữ liệu", "Dung lượng và AI", "Hết cảm giác chờ"])
for p in find(s, 121).text_frame.paragraphs:
    for r in p.runs:
        r.font.size = Pt(34)
numbered(s)

# ---------------------------------------------------------------- I. Overview
divider("TỔNG QUAN", "BÀI TOÁN, CÁCH ĐO VÀ KẾT QUẢ CHUNG")

s = content("BODIFY VÀ BÀI TOÁN", "Ứng dụng tập luyện, ghi bữa ăn, huấn luyện viên AI")
bw, bh, by = 300, 130, 250
nodes = [(81, "App", "Flutter · Android"), (531, "API", "FastAPI · Railway"), (981, "Database", "PostgreSQL · Supabase")]
for x, a, b in nodes:
    box(s, x, by, bw, bh, OR, MSO_SHAPE.ROUNDED_RECTANGLE)
    tb(s, x, by + 22, bw, 50, a, size=36, color=DK, font=TF, align=PP_ALIGN.CENTER)
    tb(s, x, by + 80, bw, 30, b, size=20, color=DK, align=PP_ALIGN.CENTER)
arrow(s, 381, by + bh / 2, 531, by + bh / 2)
arrow(s, 831, by + bh / 2, 981, by + bh / 2)
for x, a, b in [(531, "Kho ảnh, video", "Cloudflare R2"), (981, "AI Coach", "Gemini")]:
    box(s, x, 440, bw, 90, PANEL, MSO_SHAPE.ROUNDED_RECTANGLE, line=OR)
    tb(s, x, 452, bw, 36, a, size=24, color=CR, bold=True, align=PP_ALIGN.CENTER)
    tb(s, x, 490, bw, 30, b, size=18, color=MUTED, align=PP_ALIGN.CENTER)
arrow(s, 681, by + bh, 681, 440)
arrow(s, 831, by + bh - 10, 1041, 440)
tb(s, 81, 590, 1280, 40, "TRƯỚC KHI TỐI ƯU, MỘT LƯỢT DÙNG 6 MÀN HÌNH TỐN:", size=22, color=OR, bold=True)
for k, (big, lbl) in enumerate([("12,6 s", "chờ server"), ("245", "câu SQL"), ("125 KB", "dữ liệu mỗi lần mở lại")]):
    tb(s, 81 + k * 430, 630, 420, 70, [[(big, {"font": TF, "size": 48, "color": OR}), ("  " + lbl, {"size": 24})]],
       anchor=MSO_ANCHOR.MIDDLE)
notes(s, "Kịch bản đo: đăng nhập, Home, danh sách bài tập, lịch tập 48 bài, tìm món ăn, nhật ký bữa ăn. "
         "Ba con số này là điểm xuất phát của mọi so sánh phía sau.")

s = dup(T[17])
set_lines(find(s, 330), ["PHƯƠNG PHÁP ĐO"])
set_lines(find(s, 331), ["ĐO TRƯỚC, ĐỔI MỘT THỨ, ĐO LẠI"])
set_lines(find(s, 339), ["Đối chứng"])
set_lines(find(s, 340), ["Bản gốc, cùng DB, cùng dữ liệu"])
set_lines(find(s, 333), ["Bậc thang"])
set_lines(find(s, 334), ["Bật lần lượt S0 → S5"])
set_lines(find(s, 336), ["Đo"])
set_lines(find(s, 337), ["Server-Timing tự viết, trung vị 5 lần"])
numbered(s)
notes(s, "Server-Timing là middleware nhóm tự viết: mỗi response mang theo thời gian xử lý, thời gian SQL "
         "và số câu SQL. Nhờ vậy mỗi bước đo được riêng, không đoán. Số liệu đo lại ngày 07/12/2026.")

stat("KẾT QUẢ CHUNG", "MỘT LƯỢT DÙNG 6 MÀN, CÙNG DATABASE, CÙNG DỮ LIỆU", "12,6 s → 2,10 s",
     "−83% thời gian · −88% câu SQL · −99% dữ liệu khi mở lại")

# ---------------------------------------------------------------- II. One request
divider("TRỌN MỘT REQUEST", "ĐI THEO MỘT REQUEST TỪ APP ĐẾN DATABASE VÀ VỀ LẠI")

s = content("HÀNH TRÌNH CỦA MỘT REQUEST", "Mỗi chặng một kỹ thuật, cộng lại thành kết quả")
stages = [("1 · Gửi đi", "Gộp request", "4 → 1", "request / màn"),
          ("2 · Xác thực", "Kiểm token tại chỗ", "354 → 126", "ms mở app"),
          ("3 · Truy vấn", "Bỏ N+1", "196 → 8", "câu SQL"),
          ("4 · Trả về", "Nén + ETag/304", "125 → 1,7", "KB mở lại")]
cw, gap, x0, y0 = 296, 32, 81, 230
for k, (st, tech, num, unit) in enumerate(stages):
    x = x0 + k * (cw + gap)
    box(s, x, y0, cw, 330, OR, MSO_SHAPE.ROUNDED_RECTANGLE)
    tb(s, x + 18, y0 + 20, cw - 36, 30, st.upper(), size=18, color=DK, bold=True)
    tb(s, x + 18, y0 + 60, cw - 36, 80, tech, size=26, color=DK, bold=True)
    tb(s, x + 18, y0 + 175, cw - 36, 60, num, size=38, color=DK, font=TF)
    tb(s, x + 18, y0 + 240, cw - 36, 60, unit, size=18, color=DK)
    if k < 3:
        arrow(s, x + cw + 2, y0 + 165, x + cw + gap - 2, y0 + 165, CR)
box(s, 81, 600, 1280, 100, PANEL, MSO_SHAPE.ROUNDED_RECTANGLE)
tb(s, 111, 600, 1220, 100,
   [[("Kết hợp cả bốn chặng:  ", {"color": OR, "bold": True}),
     ("12,6 s → 2,10 s  ·  245 → 30 câu SQL  ·  125 → 1,2 KB", {"font": TF, "size": 30})]],
   size=26, anchor=MSO_ANCHOR.MIDDLE)
notes(s, "Đây là bức tranh tổng: lấy trọn một request của một màn, xem nó tốn thời gian ở đâu. "
         "Bốn slide tiếp theo đi lần lượt từng chặng.")

shot_slide("MÀN HOME CẦN NHỮNG API NÀO", "Mỗi khung đỏ là một request riêng",
           ["img/ann_home.png", "img/ann_home2b.png"],
           [(1, "GET /profile", "Tên người dùng"),
            (2, "GET /body-metrics/latest", "Chỉ số BMI mới nhất"),
            (3, "GET /progress/activity", "Biểu đồ hoạt động 20 tuần")],
           [[("Trước: ", {"bold": True, "color": OR}), ("4 request, tính cả lịch sử tập. ", {}),
             ("Sau: ", {"bold": True, "color": OR}), ("1 request GET /home trả đủ cả bốn phần.", {})]],
           "Ảnh chụp app thật trên emulator, tài khoản đo. Request thứ tư là lịch sử tập 7 ngày, "
           "Home tải sẵn cho tab Theo dõi. Hai ô nhịp tim, bước chân đọc từ điện thoại, không gọi API.")

idea("GỘP CÁC REQUEST CỦA MỘT MÀN", "Chặng 1 · Gửi đi",
     "Một màn cần nhiều mẩu dữ liệu, mỗi mẩu một request. Mỗi request lại tự đi qua mạng, "
     "tự kiểm token, tự mở kết nối database.",
     ["Server trả một gói chứa đủ dữ liệu cho cả màn",
      "App gửi gói này sớm, trước khi màn hình dựng xong",
      "Mỗi phần giao diện tự lấy đúng phần của mình trong gói"],
     [("Màn Home · số request", "4", "1"), ("Màn Home · thời gian", "840 ms", "351 ms")],
     "Áp dụng đầu tiên cho màn Home; cả kịch bản giảm từ 10 xuống 7 request",
     "Ý chung: một màn hình, một chuyến đi. Màn Home là ví dụ: hồ sơ, cân nặng, lịch sử tập, heatmap "
     "trước là 4 request, giờ là 1. Câu SQL của Home cũng giảm từ 8 xuống 5.")

idea("KIỂM TRA TOKEN TẠI CHỖ", "Chặng 2 · Xác thực",
     "Mỗi request đều gửi token sang dịch vụ đăng nhập để hỏi \"token này còn hợp lệ không\": "
     "thêm một chuyến mạng trước khi làm việc thật.",
     ["Tải khoá công khai một lần, giữ trong bộ nhớ một giờ",
      "Tự kiểm chữ ký, hạn dùng, nơi phát hành ngay trên server",
      "Ghép kiểm tra phiên đăng nhập vào câu SQL đọc hồ sơ sẵn có"],
     [("Mở app · /auth/me", "354 ms", "126 ms"), ("Gọi dịch vụ đăng nhập / request", "1", "0")],
     "Bước S0 → S1",
     "Phần kiểm chữ ký dùng thư viện mật mã chuẩn; phần cache khoá, xử lý đổi khoá và kiểm phiên do nhóm viết. "
     "Điều quan trọng: đăng xuất vẫn có hiệu lực ngay, vì phiên được kiểm trong cùng câu SQL.")

shot_slide("MÀN LỊCH TẬP: DỮ LIỆU CỦA MỖI BÀI", "Một ngày tập, mỗi dòng cần nhiều bảng",
           ["img/ann_cal3.png"],
           [(1, "Lịch tháng", "Ngày nào có lịch, ngày nào đã tập"),
            (2, "Mỗi bài tập", "Tên (bảng dịch), ảnh (bảng media), set kế hoạch, set đã tập")],
           [[("Trước: ", {"bold": True, "color": OR}), ("đọc riêng cho từng bài, 48 bài thành 196 câu SQL. ", {}),
             ("Sau: ", {"bold": True, "color": OR}), ("mỗi bảng một câu cho cả màn, còn 8 câu.", {})]],
           "Khung 2 lặp lại cho từng bài. Đây là dạng N+1: số câu SQL tăng theo số bài trên màn.")

idea("BỎ N+1 KHI ĐỌC DỮ LIỆU", "Chặng 3 · Truy vấn",
     "Lịch tập 48 bài: đọc ngày, rồi mỗi ngày đọc bài, mỗi bài đọc set, mỗi bài đọc tên và ảnh. "
     "Số câu SQL tăng theo số bài.",
     ["Mỗi tầng dữ liệu một câu SQL cho cả màn, bất kể bao nhiêu bài",
      "Tự ghép cây ngày → bài → set trong bộ nhớ",
      "Áp dụng cho lịch tập, lịch sử tập, tìm món ăn"],
     [("Lịch tập · câu SQL", "196", "8"), ("Lịch tập · thời gian", "8.274 ms", "427 ms")],
     "Bước S2 → S3 · cả kịch bản 11,4 s → 2,6 s",
     "Đây là bước giảm nhiều nhất của cả dự án. Tìm món ăn cũng giảm từ 27 xuống 3 câu SQL, 1.443 xuống 368 ms.")

idea("NÉN VÀ ETAG: KHÔNG GỬI LẠI CÁI ĐÃ CÓ", "Chặng 4 · Trả về",
     "Mỗi lần mở lại danh sách bài tập, bộ lọc, chi tiết, server gửi lại nguyên JSON dù không có gì đổi.",
     ["Tự viết middleware ETag: băm nội dung thành một mã",
      "App gửi lại mã cũ; trùng thì server trả 304, không kèm nội dung",
      "Nội dung trên 1 KB được nén gzip"],
     [("Mở lần đầu", "125 KB", "18,2 KB"), ("Mở lại", "125 KB", "1,7 KB")],
     "Bước S3 → S4 · ước tính trên mạng 1 Mbit/s: truyền 1,0 s → 0,01 s khi mở lại",
     "Trên wifi tốt, thời gian gần như không đổi (2,58 → 2,90 s là dao động mạng). Lợi ích nằm ở mạng di động yếu: "
     "125 KB ở 1 Mbit/s mất khoảng 1 giây, 1,7 KB chỉ khoảng 0,01 giây. Đây là phép tính từ số byte đo được, không phải đo trên 3G.")

s = content("KẾT HỢP LẠI: TỪNG BẬC", "Thời gian cả kịch bản 6 màn sau mỗi bước, giây")
cd = CategoryChartData()
cd.categories = ["S0 gốc", "S1 token", "S2 URL ảnh", "S3 bỏ N+1", "S4 ETag", "S5 gộp request"]
cd.add_series("Thời gian (s)", (12.64, 12.76, 11.43, 2.58, 2.90, 2.10))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Pt(81), Pt(210), Pt(1280), Pt(500), cd)
ch = gf.chart
ch.has_legend = False
ch.has_title = False
ch.font.size = Pt(18)
ch.font.name = BF
ch.font.color.rgb = CR
plot = ch.plots[0]
plot.gap_width = 60
plot.has_data_labels = True
dl = plot.data_labels
dl.number_format = '0.00" s"'
dl.number_format_is_linked = False
dl.position = XL_LABEL_POSITION.OUTSIDE_END
dl.font.size = Pt(20)
dl.font.color.rgb = CR
ser = plot.series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = MUTED
for i in (3, 5):
    pt = ser.points[i]
    pt.format.fill.solid()
    pt.format.fill.fore_color.rgb = OR
va = ch.value_axis
va.visible = False
va.has_major_gridlines = False
ca = ch.category_axis
ca.format.line.color.rgb = MUTED
ca.tick_labels.font.color.rgb = CR
ca.tick_labels.font.size = Pt(18)
notes(s, "Cột cam là hai mốc đáng nói: bỏ N+1 (bước lớn nhất) và điểm cuối 2,10 s. "
         "S4 nhích lên 0,3 s là dao động mạng: bước đó giảm byte, không nhắm vào thời gian.")

s = content("KẾT HỢP LẠI: BẢNG SỐ", "Trung vị 5 lần mỗi bước · đo lại ngày 07/12/2026")
rows = [["Bước", "Thay đổi", "Câu SQL", "Thời gian", "Lần đầu", "Mở lại"],
        ["S0", "Bản gốc", "245", "12,64 s", "125,0 KB", "125,0 KB"],
        ["S1", "Kiểm token tại chỗ", "245", "12,76 s", "125,0 KB", "125,0 KB"],
        ["S2", "URL ảnh ổn định", "245", "11,43 s", "125,0 KB", "125,0 KB"],
        ["S3", "Bỏ N+1", "33", "2,58 s", "125,0 KB", "125,0 KB"],
        ["S4", "Nén + ETag/304", "33", "2,90 s", "18,2 KB", "1,7 KB"],
        ["S5", "Gộp request màn Home", "30", "2,10 s", "17,3 KB", "1,2 KB"],
        ["", "Tổng", "−88%", "−83%", "−86%", "−99%"]]
t = table(s, 81, 215, 1280, rows, [110, 430, 170, 190, 190, 190], size=22, row_h=54, right_from=2)
for j in range(6):
    t.table.cell(7, j).fill.fore_color.rgb = PANEL
    for r in t.table.cell(7, j).text_frame.paragraphs[0].runs:
        r.font.color.rgb = OR
        r.font.bold = True

# ---------------------------------------------------------------- III. Database
divider("TỐI ƯU CƠ SỞ DỮ LIỆU", "INDEX, RÀNG BUỘC, THUẬT TOÁN TRUY VẤN VÀ DỮ LIỆU TÍNH TRƯỚC")

idea("INDEX CHO KHOÁ NGOẠI", "Khi xoá một set đã tập",
     "Xoá một set, Postgres phải tìm mọi dòng trỏ tới nó trong ba bảng. Không có index thì quét toàn bảng: "
     "490.844 set.",
     ["Dùng EXPLAIN ANALYZE tìm chỗ quét toàn bảng",
      "Index một phần (bỏ dòng NULL), chỉ 10 MB",
      "Tạo song song, không khoá bảng khi đang chạy"],
     [("Xoá một set · kiểm khoá ngoại", "70,08 ms", "0,107 ms")],
     "Đo bằng EXPLAIN ANALYZE ngày 07/12/2026 · Seq Scan → Index Only Scan",
     "Ba bảng: personal_records 19 ms, personal_bests 13 ms, session_sets 38 ms khi chưa có index; "
     "khoảng 0,035 ms mỗi bảng khi có index. Khi đọc lần đầu từ đĩa, bản chưa index mất 0,3–1,3 giây.")

s = dup(T[14])
set_lines(find(s, 275), ["Để database tự giữ luật"])
set_lines(find(s, 277), ["Duy nhất"])
set_lines(find(s, 278), ["Index có điều kiện: mỗi người một kế hoạch đang dùng"])
set_lines(find(s, 286), ["Kỷ lục"])
set_lines(find(s, 281), ["Một câu ON CONFLICT thay cho đọc, so, rồi ghi"])
set_lines(find(s, 287), ["Sắp xếp"])
set_lines(find(s, 284), ["Ràng buộc kiểm lúc COMMIT: đổi chỗ trong một giao dịch"])
for sid in (278, 281, 284):
    for p in find(s, sid).text_frame.paragraphs:
        pPr = p._p.get_or_add_pPr()
        for ch_ in list(pPr):
            if ch_.tag in (qn("a:buChar"), qn("a:buAutoNum"), qn("a:buFont"), qn("a:buClr"), qn("a:buSzPts"), qn("a:buNone")):
                pPr.remove(ch_)
        bn = etree.Element(qn("a:buNone"))
        after = [c for c in pPr if c.tag in (qn("a:tabLst"), qn("a:defRPr"), qn("a:extLst"))]
        if after:
            after[0].addprevious(bn)
        else:
            pPr.append(bn)
        pPr.set("marL", "0"); pPr.set("indent", "0")
        p.alignment = PP_ALIGN.CENTER
        for r in p.runs:
            r.font.size = Pt(30)
numbered(s)
notes(s, "Ba kỹ thuật này thay cho khoá và kiểm tra ở tầng ứng dụng. Hai máy bấm cùng lúc thì database từ chối "
         "đúng một bên, không có trạng thái nửa vời. Kỷ lục cá nhân: trước đây phải đọc, so sánh, rồi ghi; "
         "giờ là một câu, chỉ trả về dòng khi thật sự phá kỷ lục.")

idea("ĐẾM NGƯỜI DÙNG HOẠT ĐỘNG", "Báo cáo quản trị · 30.000 tài khoản",
     "Đếm người dùng hoạt động 7 ngày, 30 ngày cho từng ngày bằng phép join cửa sổ trượt: "
     "mỗi ngày quét lại cả cửa sổ.",
     ["Gộp ngày hoạt động liên tiếp của mỗi người thành một đoạn",
      "Mỗi đoạn sinh hai sự kiện: vào và ra khỏi cửa sổ",
      "Cộng dồn sự kiện theo ngày: mỗi dòng chỉ đi qua một lần",
      "Kết quả báo cáo giữ 5 phút trong bộ nhớ server"],
     [("Báo cáo 10 tháng", "10,8 s", "1,5 s")],
     "Thuật toán do nhóm thiết kế, viết bằng SQL thuần",
     "Ý tưởng: thay vì hỏi từng ngày \"ai hoạt động trong 30 ngày qua\", ta biến mỗi chuỗi hoạt động thành "
     "khoảng thời gian rồi đếm số khoảng đang mở ở mỗi ngày bằng tổng tích luỹ.")

idea("TÍNH TRƯỚC, KHÔNG TÍNH LẠI MỖI LẦN", "Tìm món ăn · 2.098 món",
     "Mỗi lần gõ phím, câu tìm kiếm lại lọc món trùng tên và đọc thành phần của từng món một.",
     ["Lọc món trùng một lần, lưu thành cờ ẩn; tìm kiếm chỉ đọc cờ",
      "Thành phần của cả trang kết quả lấy trong một câu",
      "Tên theo ngôn ngữ chọn bằng row_number() trong cùng câu"],
     [("Tìm món · câu SQL", "27", "3"), ("Tìm món · thời gian", "1.443 ms", "368 ms")],
     "1.578 món hiển thị, 520 món trùng được ẩn",
     "Món trùng: cùng tên \"Cháo lòng\" có 9 bản khảo sát. Ta giữ bản đầy đủ nhất và ẩn phần còn lại, "
     "tính một lần sau mỗi lần nạp dữ liệu thay vì mỗi lần gõ phím.")

# ---------------------------------------------------------------- IV. Size + AI
divider("DUNG LƯỢNG VÀ AI", "ẢNH, VIDEO, APK VÀ HUẤN LUYỆN VIÊN AI")

shot_slide("DANH SÁCH BÀI TẬP: MỖI DÒNG MỘT ẢNH", "Màn được mở nhiều nhất của app",
           ["img/ann_ex1.png"],
           [(1, "Ảnh minh hoạ mỗi bài", "Trước: ảnh gốc khoảng 70 KB, URL đổi mỗi lần gọi. "
                                        "Sau: icon khoảng 7 KB, URL giữ nguyên 24 giờ")],
           [[("Một màn danh sách: ", {"bold": True, "color": OR}), ("1.088 KB → 86 KB, ", {}),
             ("mở lại không tải lại ảnh nào.", {})]],
           "Các khung đỏ là ảnh của từng dòng. Ô 50 px trên màn không cần ảnh 1000 px.")

idea("URL ẢNH ỔN ĐỊNH, ICON NHỎ", "Danh sách bài tập",
     "Mỗi lần ký URL ảnh lại ra một URL mới, nên không bộ đệm nào trúng. Danh sách lại tải ảnh gốc 70 KB "
     "chỉ để vẽ một ô 50 px.",
     ["Giữ nguyên URL đã ký trong 24 giờ cho mỗi ảnh",
      "Script tự viết sinh icon 256 px cạnh mỗi ảnh gốc",
      "App lưu ảnh theo mã bài tập, không theo URL"],
     [("Ảnh một màn danh sách", "1.088 KB", "86 KB"), ("URL giống lần trước", "0/16", "16/16")],
     "Bước S2 trong bậc thang",
     "16 bài trong 20 bài đầu danh sách có ảnh. Icon trung bình 7 KB so với ảnh gốc 70 KB.")

idea("THU NHỎ APK, VIDEO VÀ ẢNH", "Tải về và lưu trữ",
     "APK chở thư viện của mọi loại CPU. Video không phát được khi chưa tải hết. Ảnh chụp 1 MB được lưu nguyên.",
     ["Tách APK theo kiến trúc CPU, bật thu gọn mã R8",
      "Video 720 px, bỏ tiếng, đưa chỉ mục lên đầu file",
      "Ảnh tải lên mã hoá lại webp 1280 px, xoá vị trí GPS"],
     [("APK arm64", "108,1 MB", "48,2 MB"), ("10 video hướng dẫn", "13,1 MB", "3,8 MB")],
     "Ảnh bữa ăn 1.002 → 44 KB · avatar 1.002 → 25 KB",
     "Phần lớn mức giảm APK đến từ tách theo kiến trúc (49,7 MB); R8 bớt thêm 1,5 MB.")

idea("AI COACH TRẢ LỜI NHANH HƠN", "Gemini + công cụ do nhóm viết",
     "Mỗi câu hỏi cần nhiều vòng gọi mô hình: tìm bài tập, xem lịch, đề xuất. Mỗi vòng lại mở kết nối mới.",
     ["Giữ một kết nối sống cho mọi vòng: 500 → 108 ms mỗi lần gọi",
      "Vòng chỉ hiển thị thẻ bài tập thì kết thúc luôn câu trả lời",
      "Đưa lịch 7 ngày tới vào ngữ cảnh, bớt một vòng hỏi"],
     [("Trả lời (trung vị 8 câu)", "5,8 s", "3,1 s"), ("Token đầu vào", "70,6k", "48,5k")],
     "Bộ đánh giá 8 câu cố định, Gemini thật · số vòng gọi 24 → 15",
     "Vòng lặp gọi công cụ, bộ công cụ và bộ đánh giá đều do nhóm viết. "
     "Chất lượng cũng tăng: lịch toàn thân đủ chân/đẩy/kéo/bụng từ 0/3 lên 3/3.")

# ---------------------------------------------------------------- V. Perceived
divider("HẾT CẢM GIÁC CHỜ", "SERVER ĐÃ NHANH, NHƯNG NGƯỜI DÙNG VẪN THẤY KHỰNG")

stat("VẪN CÒN ĐỘ TRỄ", "MỖI LẦN CHẠM VẪN PHẢI CHỜ MỘT VÒNG MẠNG", "235 ms",
     "Sửa một món ăn: ghi 132 ms + tải lại ngày 103 ms, ngay cả trên mạng tốt")

shot_slide("NHẬT KÝ BỮA ĂN: MỘT LẦN CHẠM", "Tick một món là đã ăn",
           ["img/ann_meal3.png"],
           [(1, "Chạm để tick", "PUT /meal-items/{id}/status"),
            (2, "Tổng kcal và chất của ngày", ""),
            (3, "kcal đã ăn / dự kiến của bữa", "")],
           [[("Trước: ", {"bold": True, "color": OR}), ("chạm vào 1, chờ ghi và tải lại cả ngày rồi 2, 3 mới đổi. ", {}),
             ("Sau: ", {"bold": True, "color": OR}), ("1, 2, 3 đổi ngay khi chạm.", {})]],
           "Trước đây mỗi lần chạm là hai request nối tiếp: ghi trạng thái rồi tải lại cả ngày, 235 ms trên mạng tốt.")

idea("VẼ TRƯỚC, GỬI SAU", "Giao diện đổi ngay khi chạm",
     "Chạm vào một món: màn hình đứng yên chờ server ghi rồi tải lại cả ngày. "
     "Mạng di động chập chờn thì càng khựng.",
     ["Vẽ ngay trạng thái mới, request đi sau",
      "Tổng kcal tính lại trên máy bằng đúng quy tắc của server",
      "Lỗi thì trả lại trạng thái cũ và báo lý do",
      "Các tab được giữ sống, chỉ tải lại khi có thay đổi"],
     [("Sửa món → thấy trên màn", "235 ms", "tức thì"), ("Quay lại tab Home", "4 request", "0")],
     "Đo trên Railway 07/12/2026",
     "Không dự đoán những gì chỉ server quyết được: kết thúc buổi tập (kỷ lục, huy hiệu), đồng hồ tạm dừng, sắp xếp lại.")

idea("TẢI LƯỜI VÀ TẢI TRƯỚC", "Chỉ tải khi cần, tải sẵn khi chắc sẽ cần",
     "Video 1–2 MB tải ngay khi mở trang chi tiết dù đa số người chỉ đọc hướng dẫn. "
     "Danh sách chỉ tải trang sau khi đã cuộn tới đáy.",
     ["Video chỉ tải khi bấm phát; đã có trên máy thì giải mã sẵn",
      "Trang danh sách kế tiếp được tải trước khi cuộn tới",
      "Bộ đệm đĩa tự viết lưu JSON kèm ETag: vẽ ngay, cập nhật sau",
      "Mở app bằng hồ sơ đã nhớ, kiểm tra lại phía sau"],
     [("Bấm phát video đã lưu", "~3 s", "< 0,7 s"), ("Mở chi tiết · tải video", "1–2 MB", "0")],
     "Bước cuối: người dùng không còn thấy lag giật",
     "Đây là lớp cuối cùng: sau khi server đã nhanh, phần còn lại là che độ trễ mạng khỏi mắt người dùng.")

# ---------------------------------------------------------------- Close
s = content("TỔNG KẾT", "Chỉ số chính của từng ý tưởng")
rows = [["#", "Ý tưởng", "Chỉ số", "Trước", "Sau"],
        ["01", "Gộp request của một màn", "Thời gian Home", "840 ms", "351 ms"],
        ["02", "Kiểm token tại chỗ", "Mở app", "354 ms", "126 ms"],
        ["03", "Bỏ N+1", "SQL màn lịch tập", "196", "8"],
        ["04", "Nén + ETag/304", "Dữ liệu mở lại", "125 KB", "1,7 KB"],
        ["05", "Index khoá ngoại", "Xoá một set", "70 ms", "0,1 ms"],
        ["06", "Thuật toán đếm hoạt động", "Báo cáo 10 tháng", "10,8 s", "1,5 s"],
        ["07", "URL ổn định, icon nhỏ", "Ảnh một màn", "1.088 KB", "86 KB"],
        ["08", "Thu nhỏ APK", "APK arm64", "108,1 MB", "48,2 MB"],
        ["09", "AI Coach", "Trả lời", "5,8 s", "3,1 s"],
        ["10", "Vẽ trước, gửi sau", "Sửa món ăn", "235 ms", "tức thì"]]
table(s, 81, 215, 1280, rows, [80, 520, 320, 180, 180], size=22, row_h=44, highlight_col=4, right_from=3)
notes(s, "Cả kịch bản 6 màn: 12,6 s xuống 2,10 s, 245 xuống 30 câu SQL. Hiệu quả nhất: bỏ N+1. "
         "Người dùng cảm nhận rõ nhất: vẽ trước, gửi sau.")

s = dup(T[20])
set_lines(find(s, 384), ["THÀNH VIÊN NHÓM"])
set_lines(find(s, 385), ["Sẵn sàng giải đáp mọi thắc mắc."])
set_runs(find(s, 396), ["Lê Anh Nhật", "Đỗ Tuấn Anh", "Trương Quang Hợp", "Nguyễn Quang Huy"])
numbered(s)

s = dup(T[21])
numbered(s)

# drop the template's own slides
sld = prs.slides._sldIdLst
for sldId in list(sld)[:N_ORIG]:
    prs.part.drop_rel(sldId.rId)
    sld.remove(sldId)
prs.save(OUT)
print("slides:", len(prs.slides))
