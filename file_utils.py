from PyPDF2 import PdfReader
import docx


def extract_text(file):
    try:
        filename = file.name.lower()

        # ---------------- PDF ----------------
        if filename.endswith(".pdf"):
            reader = PdfReader(file)
            text = []

            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text.append(page_text)

            return "\n".join(text).strip()

        # ---------------- DOCX ----------------
        elif filename.endswith(".docx"):
            doc = docx.Document(file)
            text = [para.text for para in doc.paragraphs if para.text]
            return "\n".join(text).strip()

        # ---------------- TXT ----------------
        elif filename.endswith(".txt"):
            return file.read().decode("utf-8").strip()

        else:
            return "Unsupported file type"

    except Exception as e:
        return f"Error extracting text: {str(e)}"