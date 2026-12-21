"""Kilima Power: a partner document full of things the agent must ignore, and samples that exist only as pictures."""
import io, json
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Preformatted, PageBreak, Image as RLImage
import docx
from docx.shared import Inches

MONO = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
def picture(text, path, size=18):
    font = ImageFont.truetype(MONO, size)
    lines = text.splitlines(); w = max(font.getlength(l) for l in lines) + 40; h = len(lines) * (size + 8) + 40
    img = Image.new('RGB', (int(w), int(h)), (250, 250, 252)); d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(180, 180, 190))
    for i, l in enumerate(lines): d.text((20, 20 + i * (size + 8)), l, fill=(20, 20, 30), font=font)
    img.save(path); return path
def logo(path):
    img = Image.new('RGB', (300, 120), (255, 255, 255)); d = ImageDraw.Draw(img)
    d.ellipse([10, 10, 110, 110], fill=(240, 160, 30)); d.text((130, 45), 'KILIMA POWER', fill=(30, 30, 30), font=ImageFont.truetype(MONO, 22)); img.save(path); return path
def diagram(path):
    img = Image.new('RGB', (700, 220), (255, 255, 255)); d = ImageDraw.Draw(img); f = ImageFont.truetype(MONO, 18)
    for i, label in enumerate(['Airtel Money', 'Gateway', 'Kilima Power']):
        x = 30 + i * 230; d.rectangle([x, 70, x + 190, 150], outline=(40, 40, 40), width=3); d.text((x + 15, 100), label, fill=(0, 0, 0), font=f)
        if i < 2: d.line([x + 190, 110, x + 230, 110], fill=(0, 0, 0), width=3)
    img.save(path); return path

ENQ_RESPONSE = json.dumps({"respCode": "00", "respDesc": "Success", "custName": "Juma Ali", "balance": 2500}, indent=2)
PAY_REQUEST = json.dumps({"txnId": "AM-1001", "meterNo": "04123456789", "amount": 1000, "phone": "255700000111"}, indent=2)
import os
P = os.path.join(os.path.dirname(os.path.abspath(__file__)), '')
import tempfile
T = tempfile.mkdtemp() + '/'  # The pictures are only needed while the documents are made.
pics = {'logo': logo(T + 'logo.png'), 'diagram': diagram(T + 'diagram.png'),
        'enq_response': picture(ENQ_RESPONSE, T + 'enq-response.png'), 'pay_request': picture(PAY_REQUEST, T + 'pay-request.png')}

# The same content in reading order, for PDF and Word.
CONTENT = [
    ('image', 'logo', 1.6), ('title', 'Kilima Power Partner Integration Guide'), ('p', 'Confidential. Version 3.2, 14 March 2026.'),
    ('h', 'Document Control'),
    ('table', [['Version', 'Date', 'Author', 'Change'], ['3.0', '02/01/2026', 'J. Mwangi', 'First release'], ['3.2', '14/03/2026', 'A. Otieno', 'Added payment API']]),
    ('h', 'Table of Contents'), ('p', '1. Introduction .................... 2'), ('p', '2. Bill Enquiry .................... 3'), ('p', '3. Bill Payment .................... 4'),
    ('h', 'Contacts'),
    ('table', [['Name', 'Role', 'Email', 'Phone'], ['Jane Mwangi', 'Integration lead', 'jane@kilima.example', '+255 700 000 001']]),
    ('break',),
    ('h', '1. Introduction'), ('p', 'Kilima Power sells prepaid electricity tokens across Tanzania.'),
    ('image', 'diagram', 5.5), ('p', 'Figure 1: Integration flow between Airtel Money and Kilima Power.'),
    ('h', 'Glossary'), ('table', [['Term', 'Meaning'], ['MSISDN', 'Mobile number'], ['Token', 'Prepaid electricity code']]),
    ('h', 'Authentication'), ('p', 'Every request carries Basic authentication: Basic YWlydGVsOnMzY3JldC1wYXNz in the Authorization header.'),
    ('break',),
    ('h', '2. Bill Enquiry'), ('p', 'Validates the meter number and returns the customer name and outstanding balance.'),
    ('p', 'Method: POST'), ('p', 'URL: https://api.kilima.example/v1/enquiry'),
    ('p', 'Request parameters'),
    ('table', [['Field', 'Type', 'Mandatory', 'Description'], ['meterNo', 'String', 'M', 'Customer meter number, max 11'], ['phone', 'String', 'M', 'Customer mobile number']]),
    ('p', 'Sample request'), ('code', json.dumps({"meterNo": "04123456789", "phone": "255700000111"}, indent=2)),
    ('p', 'Sample response'), ('image', 'enq_response', 3.2),
    ('p', 'Response codes'), ('table', [['Code', 'Description'], ['00', 'Success'], ['05', 'Meter not found'], ['09', 'Pending, try again']]),
    ('break',),
    ('h', '3. Bill Payment'), ('p', 'Posts a payment for the meter and returns the electricity token.'),
    ('p', 'Request parameters'),
    ('table', [['Field', 'Type', 'Mandatory', 'Description'], ['txnId', 'String', 'M', 'Your unique transaction reference'], ['meterNo', 'String', 'M', 'Customer meter number'],
               ['amount', 'Number', 'M', 'Amount paid'], ['phone', 'String', 'M', 'Customer mobile number']]),
    ('p', 'Sample request'), ('image', 'pay_request', 3.6),
    ('p', 'Sample response'), ('code', json.dumps({"respCode": "00", "respDesc": "Success", "token": "1234-5678-9012", "receipt": "KP-77"}, indent=2)),
    ('break',),
    ('h', 'Appendix A: Error Codes'), ('table', [['Code', 'Meaning'], ['00', 'Success'], ['91', 'System unavailable']]),
    ('h', 'Disclaimer'), ('p', 'This document is provided for integration purposes only. Kilima Power accepts no liability for losses.'),
    ('h', 'Sign-off'), ('table', [['Name', 'Signature', 'Date'], ['A. Otieno', '', '14/03/2026']]),
]

ss = getSampleStyleSheet(); CODE = ParagraphStyle('c', fontName='Courier', fontSize=8.5, leading=11)
story = []
for item in CONTENT:
    kind = item[0]
    if kind == 'image': story += [RLImage(pics[item[1]], width=item[2] * 72, height=item[2] * 72 * Image.open(pics[item[1]]).height / Image.open(pics[item[1]]).width), Spacer(1, 6)]
    elif kind == 'title': story.append(Paragraph(item[1], ss['Title']))
    elif kind == 'h': story.append(Paragraph(item[1], ss['Heading2']))
    elif kind == 'p': story.append(Paragraph(item[1], ss['BodyText']))
    elif kind == 'code': story += [Preformatted(item[1], CODE), Spacer(1, 6)]
    elif kind == 'table':
        t = Table(item[1], hAlign='LEFT'); t.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), .5, colors.grey), ('FONTSIZE', (0, 0), (-1, -1), 8.5), ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey)]))
        story += [t, Spacer(1, 8)]
    elif kind == 'break': story.append(PageBreak())
SimpleDocTemplate(P + 'kilima-power.pdf', pagesize=A4).build(story)

d = docx.Document()
for item in CONTENT:
    kind = item[0]
    if kind == 'image': d.add_picture(pics[item[1]], width=Inches(item[2]))
    elif kind == 'title': d.add_heading(item[1], 0)
    elif kind == 'h': d.add_heading(item[1], 1)
    elif kind == 'p': d.add_paragraph(item[1])
    elif kind == 'code':
        for line in item[1].splitlines(): d.add_paragraph(line).runs[0].font.name = 'Courier New'
    elif kind == 'table':
        t = d.add_table(rows=len(item[1]), cols=len(item[1][0])); t.style = 'Table Grid'
        for r, row in enumerate(item[1]):
            for c, v in enumerate(row): t.cell(r, c).text = v
    elif kind == 'break': d.add_page_break()
d.save(P + 'kilima-power.docx')
print('ok')
