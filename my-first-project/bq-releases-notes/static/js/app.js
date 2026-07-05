document.addEventListener('DOMContentLoaded', () => {
    // State management
    let releaseNotes = [];
    let activeFilter = 'all';
    let searchQuery = '';
    let selectedNote = null;

    // DOM Elements
    const refreshBtn = document.getElementById('refresh-btn');
    const refreshIcon = document.getElementById('refresh-icon');
    const statusBanner = document.getElementById('status-banner');
    const closeStatusBtn = document.getElementById('close-status-btn');
    const filterButtons = document.querySelectorAll('.filter-btn');
    const searchInput = document.getElementById('search-input');
    const skeletonLoader = document.getElementById('skeleton-loader');
    const notesList = document.getElementById('notes-list');
    const emptyState = document.getElementById('empty-state');
    const retryBtn = document.getElementById('retry-btn');

    // Modal Elements
    const tweetModal = document.getElementById('tweet-modal');
    const closeModalBtn = document.getElementById('close-modal-btn');
    const cancelTweetBtn = document.getElementById('cancel-tweet-btn');
    const submitTweetBtn = document.getElementById('submit-tweet-btn');
    const tweetTextarea = document.getElementById('tweet-textarea');
    const charCountEl = document.getElementById('char-count');
    const previewBadge = document.getElementById('preview-badge');
    const previewNoteTitle = document.getElementById('preview-note-title');
    const previewNoteDate = document.getElementById('preview-note-date');

    // Fetch Release Notes from API
    async function fetchReleaseNotes() {
        showLoadingState();
        try {
            const response = await fetch('/api/release-notes');
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }
            const data = await response.json();
            
            if (data.status === 'success' && data.notes) {
                releaseNotes = data.notes;
                
                // Show status banner if we are using fallback mock data
                if (data.fallback) {
                    showStatus('⚠️ Serving cached release notes because the live feed is currently unreachable.', 'warning');
                } else {
                    showStatus('✨ Release notes loaded successfully from Google Cloud.', 'success');
                }
                
                renderNotes();
            } else {
                throw new Error('Invalid response structure');
            }
        } catch (error) {
            console.error('Failed to fetch release notes:', error);
            showStatus('❌ Failed to fetch release notes. Check your internet connection.', 'error');
            showErrorState();
        } finally {
            hideLoadingState();
        }
    }

    // Render notes inside grid with filters applied
    function renderNotes() {
        // Clear previous content
        notesList.innerHTML = '';
        
        // Filter notes
        const filteredNotes = releaseNotes.filter(note => {
            const matchesFilter = activeFilter === 'all' || note.type === activeFilter;
            
            const matchesSearch = searchQuery === '' || 
                note.title.toLowerCase().includes(searchQuery) ||
                note.content.toLowerCase().includes(searchQuery) ||
                note.date.toLowerCase().includes(searchQuery);
                
            return matchesFilter && matchesSearch;
        });

        if (filteredNotes.length === 0) {
            notesList.classList.add('hidden');
            emptyState.classList.remove('hidden');
            return;
        }

        emptyState.classList.add('hidden');
        notesList.classList.remove('hidden');

        filteredNotes.forEach(note => {
            const card = document.createElement('div');
            card.className = 'card';
            card.setAttribute('data-type', note.type);
            card.setAttribute('data-id', note.id);

            // Get badge class
            const badgeClass = `badge-${note.type.toLowerCase()}`;

            card.innerHTML = `
                <div class="card-header">
                    <span class="badge ${badgeClass}">${note.type}</span>
                    <span class="note-date">${note.date}</span>
                </div>
                <div class="card-body">
                    <h2>${escapeHtml(note.title)}</h2>
                    <div class="note-html-content">${note.content}</div>
                </div>
                <div class="card-actions">
                    <a href="${note.link}" target="_blank" class="learn-more-link">
                        Learn More <i class="fa-solid fa-arrow-right"></i>
                    </a>
                    <button class="tweet-action-btn" data-id="${note.id}">
                        <i class="fa-brands fa-x-twitter"></i> Tweet Update
                    </button>
                </div>
            `;

            // Bind tweet button event
            const tweetBtn = card.querySelector('.tweet-action-btn');
            tweetBtn.addEventListener('click', () => openTweetModal(note));

            notesList.appendChild(card);
        });
    }

    // Helper: Escape HTML to prevent injection issues in title (content remains HTML)
    function escapeHtml(text) {
        const map = {
            '&': '&amp;',
            '<': '&lt;',
            '>': '&gt;',
            '"': '&quot;',
            "'": '&#039;'
        };
        return text.replace(/[&<>"']/g, function(m) { return map[m]; });
    }

    // Helper: Strip HTML tags to get plain text for Twitter
    function stripHtml(html) {
        const tmp = document.createElement("DIV");
        tmp.innerHTML = html;
        return tmp.textContent || tmp.innerText || "";
    }

    // Show/Hide Loading status (Button spinner & Skeleton)
    function showLoadingState() {
        refreshBtn.disabled = true;
        refreshIcon.classList.add('spinning');
        
        skeletonLoader.classList.remove('hidden');
        notesList.classList.add('hidden');
        emptyState.classList.add('hidden');
    }

    function hideLoadingState() {
        refreshBtn.disabled = false;
        // Keep spinning for a tiny moment for smooth visual feel
        setTimeout(() => {
            refreshIcon.classList.remove('spinning');
        }, 400);
        
        skeletonLoader.classList.add('hidden');
    }

    function showErrorState() {
        notesList.classList.add('hidden');
        emptyState.classList.remove('hidden');
    }

    // Show Custom Alerts
    function showStatus(message, type) {
        statusBanner.classList.remove('hidden', 'success-mode');
        const msgEl = statusBanner.querySelector('.status-message');
        msgEl.textContent = message;

        if (type === 'success') {
            statusBanner.classList.add('success-mode');
        }

        // Auto fade out after 8 seconds unless it's a critical error
        if (type !== 'error') {
            setTimeout(() => {
                statusBanner.classList.add('hidden');
            }, 8000);
        }
    }

    // Tweet Modal Logic
    function openTweetModal(note) {
        selectedNote = note;
        
        // Modal Preview info
        previewBadge.className = `badge badge-${note.type.toLowerCase()}`;
        previewBadge.textContent = note.type;
        previewNoteTitle.textContent = note.title;
        previewNoteDate.textContent = note.date;

        // Clean plain text summary of description
        const plainDesc = stripHtml(note.content).trim();
        
        // Construct optimized draft
        let draftTitle = note.title;
        if (draftTitle.startsWith("BigQuery:")) {
            draftTitle = draftTitle.substring(9).trim();
        }

        // Limit the text representation to fit well within X's 280 limit
        const prefix = `📢 BigQuery Update: ${draftTitle}\n\n`;
        const suffix = `\n\n#GoogleCloud #BigQuery`;
        
        // Find remaining space for description
        // URL is counted as 23 characters by Twitter's link shortener (t.co)
        const urlLength = 23;
        const availableDescLength = 280 - prefix.length - suffix.length - urlLength - 10; // extra padding
        
        let descSnippet = plainDesc;
        if (plainDesc.length > availableDescLength) {
            descSnippet = plainDesc.substring(0, availableDescLength - 3) + "...";
        }

        const draft = `${prefix}${descSnippet}${suffix}`;
        
        tweetTextarea.value = draft;
        updateCharCount();

        // Show Modal
        tweetModal.classList.remove('hidden');
        tweetTextarea.focus();
    }

    function closeTweetModal() {
        tweetModal.classList.add('hidden');
        selectedNote = null;
    }

    function updateCharCount() {
        const text = tweetTextarea.value;
        
        // Twitter counts URLs as 23 chars. Let's find any http/https URL.
        const urlRegex = /https?:\/\/[^\s]+/g;
        let length = text.length;
        
        // Replace all URL lengths in estimate
        const urls = text.match(urlRegex) || [];
        urls.forEach(url => {
            length = length - url.length + 23;
        });

        // If we have selectedNote, X intent automatically appends the link url
        // if we send it in the 'url' query parameter. If we don't manually type the link
        // in textarea, let's account for it.
        const hasManualLink = text.includes(selectedNote?.link);
        if (!hasManualLink && selectedNote) {
            length += 24; // 23 characters for url + 1 character for space
        }

        charCountEl.textContent = length;

        if (length > 280) {
            charCountEl.className = 'char-counter error';
            submitTweetBtn.disabled = true;
        } else if (length > 250) {
            charCountEl.className = 'char-counter warning';
            submitTweetBtn.disabled = false;
        } else {
            charCountEl.className = 'char-counter';
            submitTweetBtn.disabled = false;
        }
    }

    function submitTweet() {
        if (!selectedNote) return;

        let tweetText = tweetTextarea.value;
        const tweetUrl = selectedNote.link;

        // If user already included the link in the textarea, don't pass the URL param separately
        // to avoid duplicate links appearing in the tweet body
        let shareUrl = '';
        if (tweetText.includes(tweetUrl)) {
            shareUrl = `https://twitter.com/intent/tweet?text=${encodeURIComponent(tweetText)}`;
        } else {
            shareUrl = `https://twitter.com/intent/tweet?text=${encodeURIComponent(tweetText)}&url=${encodeURIComponent(tweetUrl)}`;
        }

        // Open Twitter/X intent in new tab
        window.open(shareUrl, '_blank', 'width=550,height=420,referrerpolicy=no-referrer');
        closeTweetModal();
    }

    // Event Listeners
    refreshBtn.addEventListener('click', fetchReleaseNotes);
    retryBtn.addEventListener('click', fetchReleaseNotes);
    
    closeStatusBtn.addEventListener('click', () => {
        statusBanner.classList.add('hidden');
    });

    // Filtering Tabs
    filterButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            filterButtons.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            activeFilter = btn.getAttribute('data-filter');
            renderNotes();
        });
    });

    // Search bar matching
    searchInput.addEventListener('input', (e) => {
        searchQuery = e.target.value.toLowerCase().trim();
        renderNotes();
    });

    // Modal control events
    closeModalBtn.addEventListener('click', closeTweetModal);
    cancelTweetBtn.addEventListener('click', closeTweetModal);
    submitTweetBtn.addEventListener('click', submitTweet);
    tweetTextarea.addEventListener('input', updateCharCount);

    // Close modal on click outside content box
    tweetModal.addEventListener('click', (e) => {
        if (e.target === tweetModal) {
            closeTweetModal();
        }
    });

    // Escape key closes modal
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !tweetModal.classList.contains('hidden')) {
            closeTweetModal();
        }
    });

    // Initialize - Fetch initial set of notes
    fetchReleaseNotes();
});
