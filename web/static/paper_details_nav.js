(function() {
      function apply() {
        const navLinks = document.querySelectorAll('aside nav[data-active-classes] a');
        navLinks.forEach(link => {
          if (link.getAttribute('data-path') === 'research-library') {
            link.className = 'flex items-center gap-space-sm px-space-md py-space-sm rounded-lg font-body-md text-body-md bg-primary-container text-on-primary-container font-medium shadow-sm transition-all';
          } else if (link.getAttribute('data-path') === 'dashboard') {
            link.className = 'flex items-center gap-space-sm px-space-md py-space-sm rounded-lg font-body-md text-body-md text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-all';
          }
        });
      }
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', apply);
      } else {
        apply();
      }
    })();
