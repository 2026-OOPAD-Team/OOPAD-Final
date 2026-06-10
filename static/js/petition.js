/**
 * UC-15 Petition Assistant Module
 * 
 * Encapsulates the logic for email template generation, variable replacement,
 * and localStorage persistence for custom student templates.
 */
class PetitionAssistant {
    constructor(config) {
        this.modal = document.getElementById(config.modalId);
        this.openBtn = document.getElementById(config.openBtnId);
        this.editor = document.getElementById(config.editorId);
        this.charCount = document.getElementById(config.charCountId);
        this.saveBtn = document.getElementById(config.saveBtnId);
        this.sendBtn = document.getElementById(config.sendBtnId);
        this.copyBtn = document.getElementById(config.copyBtnId);
        this.tabs = document.querySelectorAll(config.tabClass);
        
        this.data = config.data; 
        this.maxChars = config.maxChars || 500;
        this.currentSubject = "";

        if (this.editor) {
            this.init();
        }

        // Listen for ESC key globally to close modal
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && this.modal && !this.modal.classList.contains('hidden')) {
                this.hide();
            }
        });
    }

    init() {
        // Modal toggling
        if (this.openBtn) {
            this.openBtn.addEventListener('click', () => this.show());
        }

        // Variable sync
        this.editor.addEventListener('input', () => this.updateCharCount());

        // Tabs logic
        this.tabs.forEach(tab => {
            tab.addEventListener('click', (e) => this.handleTabClick(e.currentTarget));
        });

        // Actions
        if (this.saveBtn) {
            this.saveBtn.addEventListener('click', () => this.saveCustomTemplate());
        }

        if (this.copyBtn) {
            this.copyBtn.addEventListener('click', () => this.copyToClipboard());
        }

        if (this.sendBtn) {
            this.sendBtn.addEventListener('click', () => this.sendEmail());
            // Honest degradation: when the teacher has no usable email
            // (scraped placeholders are blanked server-side), disable the
            // primary CTA up front instead of alert()-ing after the click.
            // The copy flow stays available.
            if (!this.data.teacherEmail || this.data.teacherEmail.trim() === "") {
                this.sendBtn.disabled = true;
                this.sendBtn.textContent = "教師信箱缺漏，請複製內容自行寄送";
                this.sendBtn.style.opacity = '.55';
                this.sendBtn.style.cursor = 'not-allowed';
            }
        }

        // Load first template by default
        if (this.tabs.length > 0) {
            this.tabs[0].click();
        }
    }

    show() {
        if (this.modal) {
            this.modal.classList.remove('hidden');
            document.body.style.overflow = 'hidden'; // Prevent scrolling
        }
    }

    hide() {
        if (this.modal) {
            this.modal.classList.add('hidden');
            document.body.style.overflow = ''; // Restore scrolling
        }
    }

    updateCharCount() {
        if (this.charCount) {
            this.charCount.textContent = this.editor.value.length + " / " + this.maxChars;
        }
    }

    // Fix unicode escape and apply variables
    processText(text) {
        if (!text) return "";
        // 1. Fix unicode newlines from escapejs
        let clean = text.replace(/\\u000A/g, '\n').replace(/\\u000D/g, '');
        // 2. Immediate variable replacement
        return clean
            .replace(/{teacher}/g, this.data.teacherName)
            .replace(/{course}/g, this.data.courseName)
            .replace(/{course_code}/g, this.data.courseCode)
            .replace(/{student_name}/g, this.data.studentName)
            .replace(/{student_id}/g, this.data.studentId)
            .replace(/{dept}/g, this.data.studentDept);
    }

    handleTabClick(tab) {
        // UI Update
        this.tabs.forEach(t => {
            t.classList.remove('bg-indigo-600', 'text-white', 'shadow-md');
            t.classList.add('bg-gray-100', 'text-gray-600');
        });
        tab.classList.remove('bg-gray-100', 'text-gray-600');
        tab.classList.add('bg-indigo-600', 'text-white', 'shadow-md');

        // Content Update
        let rawBody = "";
        if (tab.id === 'custom-template-tab') {
            rawBody = localStorage.getItem('custom_petition_body') || "";
        } else {
            rawBody = tab.getAttribute('data-body') || "";
        }
        
        this.editor.value = this.processText(rawBody);
        
        const rawSubject = tab.getAttribute('data-subject') || ("[加簽申請] " + this.data.courseCode + " " + this.data.courseName);
        this.currentSubject = this.processText(rawSubject);
        
        this.updateCharCount();
    }

    saveCustomTemplate() {
        localStorage.setItem('custom_petition_body', this.editor.value);
        if (this.saveBtn) {
            const originalText = this.saveBtn.innerText;
            this.saveBtn.innerText = '已儲存！';
            setTimeout(() => { this.saveBtn.innerText = originalText; }, 2000);
        }
    }

    copyToClipboard() {
        this.editor.select();
        navigator.clipboard.writeText(this.editor.value).then(() => {
            const originalText = this.copyBtn.innerText;
            this.copyBtn.innerText = "已複製！";
            this.copyBtn.classList.add('bg-green-500', 'text-white');
            setTimeout(() => {
                this.copyBtn.innerText = originalText;
                this.copyBtn.classList.remove('bg-green-500', 'text-white');
            }, 2000);
        });
    }

    sendEmail() {
        // Defensive guard only — the button is disabled in init() when
        // the email is missing, so this path shouldn't be reachable.
        if (!this.data.teacherEmail || this.data.teacherEmail.trim() === "") {
            return;
        }

        const finalBody = this.editor.value;
        const finalSubject = this.currentSubject;
        
        // Windows 10 mailto refinement
        const mailtoUrl = `mailto:${this.data.teacherEmail}?subject=${encodeURIComponent(finalSubject)}&body=${encodeURIComponent(finalBody)}`;
        window.location.href = mailtoUrl;
    }
}

// Global initialization helper
window.initPetitionAssistant = function(config) {
    return new PetitionAssistant(config);
};

// Auto-initialization helper for OOAD modularity
document.addEventListener('DOMContentLoaded', () => {
    const configEl = document.getElementById('petition-config');
    if (configEl) {
        try {
            const config = JSON.parse(configEl.textContent);
            window.petitionAssistant = window.initPetitionAssistant(config);
        } catch (e) {
            console.error('Failed to auto-init Petition Assistant:', e);
        }
    }
});
