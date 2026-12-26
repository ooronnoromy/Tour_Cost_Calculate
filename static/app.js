(() => {
    'use strict';
    const $ = (selector, root = document) => root.querySelector(selector);
    const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
    const root = document.documentElement;
    const money = (value) => '৳' + Number(value || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    /* Theme */
    function syncTheme() {
        const dark = root.dataset.theme === 'dark';
        $('meta[name="theme-color"]').content = dark ? '#170c1e' : '#f7f5f9';
        $$('[data-theme-label]').forEach((label) => { label.textContent = dark ? 'Light theme' : 'Dark theme'; });
    }
    $$('[data-theme-toggle]').forEach((button) => button.addEventListener('click', () => {
        root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
        try { localStorage.setItem('tourcost-theme', root.dataset.theme); } catch (error) { /* storage blocked */ }
        syncTheme();
    }));
    syncTheme();

    /* Messages: confirmations leave on their own, problems stay until dismissed. */
    $$('.toast-note').forEach((note) => {
        $('[data-dismiss-toast]', note).addEventListener('click', () => note.remove());
        if (note.matches('.is-success, .is-info')) setTimeout(() => note.remove(), 5000);
    });

    /* Forms: confirm destructive ones, then block double submits. */
    const confirmModal = $('#confirmModal');
    let pendingForm = null;
    confirmModal && $('[data-confirm-yes]', confirmModal).addEventListener('click', () => {
        const form = pendingForm;
        if (!form) return;
        form.dataset.confirmed = 'true';
        bootstrap.Modal.getInstance(confirmModal).hide();
        form.requestSubmit();
    });
    document.addEventListener('submit', (event) => {
        const form = event.target;
        if (form.dataset.confirm && form.dataset.confirmed !== 'true') {
            event.preventDefault();
            pendingForm = form;
            $('[data-confirm-text]', confirmModal).textContent = form.dataset.confirm;
            bootstrap.Modal.getOrCreateInstance(confirmModal).show();
            return;
        }
        if (event.defaultPrevented || form.method === 'get') return;
        const button = event.submitter || $('button[type="submit"]', form);
        if (button) {
            button.classList.add('is-loading');
            setTimeout(() => { button.disabled = true; }, 0);
        }
    });
    // Coming back with the browser's Back button must not leave buttons stuck.
    window.addEventListener('pageshow', (event) => {
        if (event.persisted) $$('.is-loading').forEach((button) => { button.disabled = false; button.classList.remove('is-loading'); });
    });
    $$('[data-autosubmit]').forEach((field) => field.addEventListener('change', () => field.form.requestSubmit()));

    $$('[data-password-toggle]').forEach((button) => {
        const input = document.getElementById(button.getAttribute('aria-controls'));
        button.addEventListener('click', () => {
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            button.setAttribute('aria-pressed', String(show));
            button.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
        });
    });

    /* Category chips write into the text field, so custom categories still work. */
    $$('[data-chips-for]').forEach((group) => {
        const input = document.getElementById(group.dataset.chipsFor);
        const sync = () => $$('.chip', group).forEach((chip) => {
            chip.setAttribute('aria-pressed', String(chip.dataset.value.toLowerCase() === input.value.trim().toLowerCase()));
        });
        group.addEventListener('click', (event) => {
            const chip = event.target.closest('.chip');
            if (!chip) return;
            input.value = chip.dataset.value;
            sync();
        });
        input.addEventListener('input', sync);
        input.addEventListener('sync', sync);
        sync();
    });

    /* Sheets: the button that opens one can set its form action and field values. */
    $$('.modal').forEach((modal) => {
        modal.addEventListener('show.bs.modal', (event) => {
            const opener = event.relatedTarget;
            const form = $('form', modal);
            // On phones the delete button lives in the edit sheet and drives the row's own form.
            const remove = $('[data-sheet-delete]', modal);
            if (remove) {
                const rowForm = opener && $('form[data-confirm]', opener.closest('.row-actions') || document.createElement('i'));
                remove.hidden = !rowForm;
                remove.onclick = () => {
                    modal.addEventListener('hidden.bs.modal', () => rowForm.requestSubmit(), { once: true });
                    bootstrap.Modal.getInstance(modal).hide();
                };
            }
            if (!opener || !form) return;
            if (opener.dataset.action) form.action = opener.dataset.action;
            if (!opener.dataset.fill) return;
            Object.entries(JSON.parse(opener.dataset.fill)).forEach(([name, value]) => {
                const field = form.elements[name];
                if (!field) return;
                // Someone who has left the tour can still be the payer of an old expense.
                if (name === 'paid_by' && value && !Array.from(field.options).some((option) => option.value === value)) field.add(new Option(value, value));
                field.value = value;
                field.dispatchEvent(new Event('sync'));
            });
        });
        modal.addEventListener('shown.bs.modal', () => {
            const first = $('.amount-hero input', modal);
            if (first && !first.value) first.focus();
        });
    });

    /* The quick-add sheet lists the travellers of whichever tour is chosen. */
    const quickTour = $('#quickTour');
    quickTour && quickTour.addEventListener('change', () => {
        const names = JSON.parse(quickTour.selectedOptions[0].dataset.names);
        $('#expensePaidBy').replaceChildren(new Option('Tour fund', ''), ...names.map((name) => new Option(name, name)));
    });

    /* Foreign prices: the last rate for each currency is remembered on this device. */
    $$('[data-convert]').forEach((box) => {
        const amount = document.getElementById(box.dataset.convert);
        const notes = document.getElementById(box.dataset.convertNotes);
        const code = $('[data-code]', box);
        const foreign = $('[data-foreign]', box);
        const rate = $('[data-rate]', box);
        const key = () => 'tourcost-rate-' + code.value;
        let written = '';
        const loadRate = () => {
            $('[data-code-label]', box).textContent = code.value;
            try { rate.value = localStorage.getItem(key()) || ''; } catch (error) { rate.value = ''; }
        };
        const convert = () => {
            const price = Number(foreign.value);
            const each = Number(rate.value);
            if (!(price > 0 && each > 0)) return;
            amount.value = (price * each).toFixed(2);
            amount.dispatchEvent(new Event('input'));
            // Keep the original price in the notes, without touching anything the user typed.
            const line = `${code.value} ${foreign.value} at ${rate.value}`;
            if (written && notes.value.includes(written)) notes.value = notes.value.replace(written, line);
            else notes.value = [notes.value.trim(), line].filter(Boolean).join(' · ');
            written = line;
        };
        code.addEventListener('change', () => { loadRate(); convert(); });
        foreign.addEventListener('input', convert);
        rate.addEventListener('input', () => {
            try { localStorage.setItem(key(), rate.value); } catch (error) { /* storage blocked */ }
            convert();
        });
        loadRate();
    });

    const preview = $('[data-preview]');
    if (preview) {
        $('#expenseAmount').addEventListener('input', (event) => {
            const total = Number(preview.dataset.total) + Math.max(Number(event.target.value) || 0, 0);
            $('[data-preview-total]', preview).textContent = money(total);
            $('[data-preview-person]', preview).textContent = money(total / Math.max(Number(preview.dataset.travelers), 1));
        });
    }

    /* Tour tabs keep their place in the address, so a reload or saved form returns there. */
    const tabs = $$('.tour-tabs [role="tab"]');
    if (tabs.length) {
        const openTab = () => {
            const tab = document.getElementById('tab-' + location.hash.slice(1));
            if (tab) bootstrap.Tab.getOrCreateInstance(tab).show();
            return tab;
        };
        tabs.forEach((tab) => tab.addEventListener('shown.bs.tab', () => {
            history.replaceState(null, '', '#' + tab.id.slice(4));
            tab.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        }));
        if (openTab()) {
            const strip = $('.tour-tabs');
            const showTabs = () => {
                const offset = parseFloat(getComputedStyle(strip).top) || 0;
                window.scrollTo(0, strip.getBoundingClientRect().top + scrollY - offset);
            };
            showTabs();
            // Text above the tabs reflows when the web font arrives.
            document.fonts.ready.then(showTabs);
        }
        window.addEventListener('hashchange', openTab);
    }

    $$('[data-filter-list]').forEach((input) => {
        const list = document.getElementById(input.dataset.filterList);
        input.addEventListener('input', () => {
            const term = input.value.trim().toLowerCase();
            let shown = 0;
            $$('[data-filter-group]', list).forEach((group) => {
                let inGroup = 0;
                $$('[data-filter-text]', group).forEach((row) => {
                    row.hidden = !row.dataset.filterText.toLowerCase().includes(term);
                    if (!row.hidden) inGroup += 1;
                });
                group.hidden = !inGroup;
                shown += inGroup;
            });
            $('[data-filter-empty]', list).hidden = shown > 0;
        });
    });

    /* Checklist ticks save in the background; if that fails, the form posts normally. */
    $$('form[data-check]').forEach((form) => form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const box = $('button', form);
        if (box.getAttribute('aria-busy') === 'true') return;
        box.setAttribute('aria-busy', 'true');
        try {
            const response = await fetch(form.action, { method: 'POST', body: new FormData(form), headers: { Accept: 'application/json' } });
            if (!response.ok || !(response.headers.get('Content-Type') || '').includes('json')) throw new Error('Not saved');
            const result = await response.json();
            box.setAttribute('aria-checked', String(result.is_done));
            const boxes = $$('form[data-check] button');
            $('[data-check-count]').textContent = `${boxes.filter((item) => item.getAttribute('aria-checked') === 'true').length} of ${boxes.length} done`;
            box.removeAttribute('aria-busy');
        } catch (error) {
            location.reload();
        }
    }));

    $$('[data-copy]').forEach((button) => button.addEventListener('click', async () => {
        const field = document.getElementById(button.dataset.copy);
        const label = $('span', button);
        let copied = true;
        try {
            await navigator.clipboard.writeText(field.value);
        } catch (error) {
            // The clipboard API needs HTTPS; this older route covers plain HTTP on a local network.
            field.select();
            copied = document.execCommand('copy');
        }
        label.textContent = copied ? 'Copied' : 'Select and copy';
        setTimeout(() => { label.textContent = 'Copy text'; }, 2000);
    }));

    /* Chart tooltips */
    const tip = $('.chart-tip');
    document.addEventListener('pointerover', (event) => {
        const mark = event.target.closest('[data-tip]');
        tip.hidden = !mark;
        if (!mark) return;
        tip.textContent = mark.dataset.tip;
        const box = mark.getBoundingClientRect();
        const half = tip.offsetWidth / 2 + 8;
        tip.style.left = Math.min(Math.max(box.left + box.width / 2, half), innerWidth - half) + 'px';
        tip.style.top = box.top + 'px';
    });
    window.addEventListener('scroll', () => { tip.hidden = true; }, { passive: true, capture: true });

    document.addEventListener('keydown', (event) => {
        if (event.key !== '/' || event.ctrlKey || event.metaKey || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
        const search = $$('input[type="search"]').find((input) => input.offsetParent);
        if (search) { event.preventDefault(); search.focus(); }
    });

    if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => {});
})();
