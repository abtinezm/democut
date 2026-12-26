// A fragment change belongs to the router. Keyboard navigation must keep the current cut open.
export function bindSkipLink(link, main) {
  link.addEventListener('click', (event) => {
    event.preventDefault();
    main.focus({ preventScroll: true });
    main.scrollIntoView({ block: 'start' });
  });
}
