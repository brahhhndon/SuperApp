import CategoryOptions from './CategoryOptions.jsx';
import TypedSelect from './TypedSelect.jsx';

/** A purchase's category menu: letters typed on it wait for Enter (TypedSelect.jsx). */
export default function CategoryPick({ value, categories, nameOf, ...rest }) {
  return (
    <TypedSelect id="money-category" label="Category" value={value} {...rest}
      saveAs={(id) => `Save as ${id ? nameOf(id) : 'Not sorted'}`}>
      <option value="">Not sorted</option>
      <CategoryOptions categories={categories} keep={value} />
    </TypedSelect>
  );
}
