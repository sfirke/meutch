/**
 * Messaging inbox — checkbox selection &amp; bulk action bar.
 *
 * Behaviour:
 *  - Each avatar is a checkbox. Checking one starts select mode, where a
 *    click anywhere on a row toggles it; unchecking the last, the clear
 *    button or Escape ends it. Shift-click selects a range.
 *  - "Select all" toggles every conversation checkbox on the page.
 *  - Changing any individual checkbox updates the bulk-action bar.
 *  - The bulk-action bar is sticky at the bottom of the viewport;
 *    it slides in/out via CSS class toggling.
 *  - "Mark read" / "Mark unread" buttons are shown or hidden based on
 *    whether the checked conversations are all-unread, all-read, or mixed.
 *  - All hidden conversation-id inputs are kept in sync.
 */
(function () {
    'use strict';

    function init() {
        var inbox = document.getElementById('inbox');
        var selectAll = document.getElementById('select-all');
        var checkboxes = document.querySelectorAll('.conversation-checkbox');
        var bulkBar = document.getElementById('bulk-action-bar');
        var selectedCount = document.getElementById('selected-count');

        // Hidden inputs for each bulk-action form
        var archiveInput = document.getElementById('conversation-ids');
        var markReadInput = document.getElementById('conversation-ids-mark-read');
        var markUnreadInput = document.getElementById('conversation-ids-mark-unread');

        // Button forms (to show/hide based on read state)
        var markReadForm = document.getElementById('bulk-mark-read-form');
        var markUnreadForm = document.getElementById('bulk-mark-unread-form');

        if (!checkboxes.length || !bulkBar || !inbox) return;

        /**
         * Collect the values of all checked conversation checkboxes.
         */
        function getCheckedIds() {
            var ids = [];
            document.querySelectorAll('.conversation-checkbox:checked').forEach(function (cb) {
                ids.push(cb.value);
            });
            return ids;
        }

        /**
         * Determine the read/unread mix of the checked conversations.
         *
         * Returns one of 'all-unread', 'all-read', or 'mixed'.
         * A conversation is considered "unread" when its row has the
         * ``conversation-unread`` CSS class.
         */
        function getCheckedReadState() {
            var hasUnread = false;
            var hasRead = false;
            document.querySelectorAll('.conversation-checkbox:checked').forEach(function (cb) {
                var row = cb.closest('.conversation-row');
                if (row && row.classList.contains('conversation-unread')) {
                    hasUnread = true;
                } else {
                    hasRead = true;
                }
            });
            if (hasUnread && hasRead) return 'mixed';
            if (hasUnread) return 'all-unread';
            return 'all-read';
        }

        /**
         * Copy ids into every hidden input so all bulk forms submit the
         * same set of conversation IDs.
         */
        function syncHiddenInputs(ids) {
            var value = ids.join(',');
            if (archiveInput) archiveInput.value = value;
            if (markReadInput) markReadInput.value = value;
            if (markUnreadInput) markUnreadInput.value = value;
        }

        /**
         * Show / hide the Mark read and Mark unread buttons based on the
         * read state of the checked conversations.
         */
        function updateReadUnreadButtons(state) {
            if (!markReadForm || !markUnreadForm) return;

            // Reset to defaults first
            markReadForm.classList.remove('d-none');
            markUnreadForm.classList.add('d-none');

            if (state === 'all-unread') {
                // Every checked conversation is unread — only "Mark read" makes sense.
                markReadForm.classList.remove('d-none');
                markUnreadForm.classList.add('d-none');
            } else if (state === 'all-read') {
                // Every checked conversation is already read — only "Mark unread".
                markReadForm.classList.add('d-none');
                markUnreadForm.classList.remove('d-none');
            } else {
                // Mixed — show both so the user can decide.
                markReadForm.classList.remove('d-none');
                markUnreadForm.classList.remove('d-none');
            }
        }

        /**
         * Main update routine — called whenever checkbox state changes.
         */
        function updateBulkBar() {
            var ids = getCheckedIds();
            var count = ids.length;

            inbox.classList.toggle('inbox-selecting', count > 0);
            if (selectAll) {
                selectAll.checked = count === checkboxes.length;
                selectAll.indeterminate = count > 0 && count < checkboxes.length;
            }

            if (count > 0) {
                bulkBar.classList.add('bulk-action-bar--visible');
                if (selectedCount) selectedCount.textContent = count;
                syncHiddenInputs(ids);
                updateReadUnreadButtons(getCheckedReadState());
            } else {
                bulkBar.classList.remove('bulk-action-bar--visible');
                syncHiddenInputs([]);
            }
        }

        function clearSelection() {
            checkboxes.forEach(function (cb) { cb.checked = false; });
            lastClicked = null;
            updateBulkBar();
        }

        // "Select all" checkbox
        if (selectAll) {
            selectAll.addEventListener('change', function () {
                checkboxes.forEach(function (cb) { cb.checked = selectAll.checked; });
                lastClicked = null;
                updateBulkBar();
            });
        }

        // Shift-click sets every row between this one and the last one clicked.
        var boxes = Array.prototype.slice.call(checkboxes);
        var lastClicked = null;
        function pick(cb, shiftKey) {
            if (shiftKey && lastClicked && lastClicked !== cb) {
                var a = boxes.indexOf(lastClicked);
                var b = boxes.indexOf(cb);
                boxes.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (box) {
                    box.checked = cb.checked;
                });
            }
            lastClicked = cb;
        }
        checkboxes.forEach(function (cb) {
            cb.addEventListener('click', function (event) {
                pick(cb, event.shiftKey);
            });
            cb.addEventListener('change', updateBulkBar);
            // Firefox ignores a shift-click on a label, so toggle the box ourselves.
            cb.closest('.conv-select').addEventListener('click', function (event) {
                if (!event.shiftKey || event.target === cb) return;
                event.preventDefault();
                cb.checked = !cb.checked;
                pick(cb, true);
                updateBulkBar();
            });
        });

        // While selecting, a click on a row toggles it instead of opening it.
        // Enter on the link (detail 0) still opens the conversation.
        var list = document.querySelector('.conversation-list');
        if (list) {
            list.addEventListener('click', function (event) {
                var link = event.target.closest('.stretched-link');
                if (!link || !inbox.classList.contains('inbox-selecting')) return;
                if (event.ctrlKey || event.metaKey || event.detail === 0) return;
                event.preventDefault();
                var cb = link.closest('.conversation-row').querySelector('.conversation-checkbox');
                cb.checked = !cb.checked;
                pick(cb, event.shiftKey);
                updateBulkBar();
            });
        }

        var clearButton = document.getElementById('bulk-clear');
        if (clearButton) clearButton.addEventListener('click', clearSelection);

        document.addEventListener('keydown', function (event) {
            if (event.key !== 'Escape' || !inbox.classList.contains('inbox-selecting')) return;
            // Leave an Escape that is closing a menu or dialog alone.
            if (event.defaultPrevented || document.querySelector('.dropdown-menu.show, .modal.show, .offcanvas.show')) return;
            clearSelection();
        });

        // The browser can restore ticked boxes on reload or back/forward.
        updateBulkBar();
        window.addEventListener('pageshow', updateBulkBar);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
