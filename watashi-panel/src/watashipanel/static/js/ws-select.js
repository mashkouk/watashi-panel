/* The panel draws its own dropdowns instead of the browser's native popup.
   The real <select> stays in the markup (hidden, tabindex -1) so form posts,
   validation and existing page code keep reading and writing its value. */
(function () {
    // every plain select of the panel; a page that already draws its own
    // control for a select opts that one out with data-ws-select="off" (or
    // aria-hidden / a *-select-hidden class on a hidden helper)
    var SEL = 'select:not([multiple]):not([size]):not([aria-hidden="true"])' +
              ':not([class*="select-hidden"]):not([data-ws-select="off"])';

    function closeAll(except) {
        Array.prototype.forEach.call(document.querySelectorAll('.ws-select.open'), function (w) {
            if (w !== except) w.classList.remove('open');
        });
    }

    function sync(wrap) {
        var sel = wrap.querySelector('select');
        if (!sel) return;
        var out = wrap.querySelector('.ws-select-value');
        var opt = sel.options[sel.selectedIndex];
        if (out) out.textContent = opt ? opt.textContent : '';
        Array.prototype.forEach.call(wrap.querySelectorAll('.ws-select-opt'), function (li, i) {
            li.setAttribute('aria-selected', i === sel.selectedIndex ? 'true' : 'false');
        });
    }

    function open(wrap) {
        closeAll(wrap);
        sync(wrap);
        wrap.classList.add('open');
        wrap.classList.remove('up');

        var btn = wrap.querySelector('.ws-select-btn');
        var list = wrap.querySelector('.ws-select-list');
        var r = btn.getBoundingClientRect();
        // the modal body is the scroll box that clips the list, so the room
        // below has to be measured against it, not against the window
        var box = wrap.closest('.modal-body');
        var bounds = (box || document.documentElement).getBoundingClientRect();
        var below = bounds.bottom - r.bottom - 12;
        var above = r.top - bounds.top - 12;

        list.style.maxHeight = '';
        var need = list.scrollHeight + 6;
        var flipUp = below < need && above > below;
        wrap.classList.toggle('up', flipUp);
        var room = flipUp ? above : below;
        list.style.maxHeight = Math.max(96, Math.min(224, room)) + 'px';
    }

    function pick(wrap, index) {
        var sel = wrap.querySelector('select');
        if (sel.selectedIndex !== index) {
            sel.selectedIndex = index;
            sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        sync(wrap);
        wrap.classList.remove('open');
    }

    function enhance(sel) {
        if (sel.closest('.ws-select')) return;

        var wrap = document.createElement('div');
        wrap.className = 'ws-select';
        sel.parentNode.insertBefore(wrap, sel);
        wrap.appendChild(sel);
        sel.setAttribute('tabindex', '-1');

        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ws-select-btn';
        btn.setAttribute('aria-haspopup', 'listbox');
        btn.innerHTML = '<span class="ws-select-value"></span><i class="fa-solid fa-chevron-down" aria-hidden="true"></i>';

        var list = document.createElement('ul');
        list.className = 'ws-select-list';
        list.setAttribute('role', 'listbox');

        wrap.appendChild(btn);
        wrap.appendChild(list);

        function rebuild() {
            list.innerHTML = '';
            Array.prototype.forEach.call(sel.options, function (opt, i) {
                var li = document.createElement('li');
                li.className = 'ws-select-opt';
                li.setAttribute('role', 'option');
                li.textContent = opt.textContent;
                li.addEventListener('click', function () { pick(wrap, i); });
                list.appendChild(li);
            });
            sync(wrap);
        }

        btn.addEventListener('click', function (e) {
            e.stopPropagation();
            if (wrap.classList.contains('open')) wrap.classList.remove('open');
            else open(wrap);
        });

        btn.addEventListener('keydown', function (e) {
            var openNow = wrap.classList.contains('open');
            if (e.key === 'Escape') {
                wrap.classList.remove('open');
            } else if (e.key === 'ArrowDown') {
                e.preventDefault();
                if (!openNow) { open(wrap); return; }
                pick(wrap, Math.min(sel.selectedIndex + 1, sel.options.length - 1));
            } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                if (!openNow) { open(wrap); return; }
                pick(wrap, Math.max(sel.selectedIndex - 1, 0));
            } else if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                if (!openNow) open(wrap);
                else wrap.classList.remove('open');
            }
        });

        sel.addEventListener('change', function () { sync(wrap); });

        // page code sets the value in place (defaults, language switch): keep
        // the drawn label in step by watching writes on this one element
        var desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
        if (desc && desc.set) {
            Object.defineProperty(sel, 'value', {
                configurable: true,
                get: function () { return desc.get.call(this); },
                set: function (v) { desc.set.call(this, v); sync(wrap); }
            });
        }

        new MutationObserver(rebuild).observe(sel, { childList: true, subtree: true });

        rebuild();
    }

    function scan(root) {
        Array.prototype.forEach.call((root || document).querySelectorAll(SEL), enhance);
    }

    document.addEventListener('click', function () { closeAll(null); });
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') closeAll(null);
    });

    new MutationObserver(function (records) {
        records.forEach(function (r) {
            Array.prototype.forEach.call(r.addedNodes, function (n) {
                if (n.nodeType === 1) scan(n);
            });
        });
    }).observe(document.documentElement, { childList: true, subtree: true });

    window.wsSyncSelects = function (root) {
        Array.prototype.forEach.call((root || document).querySelectorAll('.ws-select'), sync);
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { scan(document); });
    } else {
        scan(document);
    }
})();
